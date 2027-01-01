"""Un-completing an instance deletes the follow-ups nobody has touched, on a real local copy."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest

from calcify.model.ports import StoreError
from calcify.model.schedules import postponed
from calcify.model.tasks import Member, Task, TaskStatus, TaskUid
from calcify.model.templates import Action, FixedAssignee, InstanceChanges, UpdateAction
from tests.reactor.helpers import (
    BARRIER,
    BIN_FIRST,
    EARLIER,
    LIMIT,
    NOON,
    RENAME,
    SAVED,
    RealActions,
    RefusingStore,
    World,
    complete_bin,
    create,
    follow_ups,
    made_from,
    real_world,
    started,
)
from tests.state.helpers import CHORES, ERRANDS
from tests.support.account import TIMEZONE, warnings

LATER = NOON + timedelta(hours=1)
TWO = (create('bins'), create('other', list_id=ERRANDS.id))
"""``bins`` makes its next instance in ``CHORES`` and one of ``other`` in ``ERRANDS``."""


@asynccontextmanager
async def chores(*actions: Action):
    """A running reactor where completing ``bins`` runs ``actions``, and completing ``rename`` renames ``other``."""
    world, store = await real_world(
        made_from('other'), made_from('bins', *(actions or TWO)), made_from('rename', UpdateAction('other', RENAME))
    )
    async with started(world):
        yield world, store


async def reopen(world: World, uid: TaskUid = 'bin'):
    _ = await world.reopen(uid)
    await world.settle()


async def complete(world: World, uid: TaskUid = 'bin', completed: datetime | None = NOON):
    _ = await world.complete(uid, completed)
    await world.settle()


async def rename_others(world: World, uid: TaskUid = 'renamer'):
    """Run the Update of ``rename``."""
    _ = await world.add(uid, 'rename')
    await complete(world, uid)


async def on_the_server(store: RefusingStore) -> dict[TaskUid, Task]:
    return {task.uid: task for list_id in (CHORES.id, ERRANDS.id) for task in (await store.load(list_id)).tasks}


@pytest.mark.parametrize('by_sync', [False, True], ids=['by a write', 'by a sync'])
def test_reopening_deletes_both_follow_ups(by_sync: bool):
    async def run():
        async with chores() as (world, store):
            await complete_bin(world)
            await world.sync()
            made = {task.uid for task in follow_ups(world).values()}
            assert len(made) == 2

            if by_sync:
                _ = store.put(replace(world.held('bin'), status=TaskStatus.NEEDS_ACTION, completed=None))
                await world.sync()
            else:
                await reopen(world)

            assert follow_ups(world) == {}
            assert made.isdisjoint(await on_the_server(store))

    asyncio.run(run())


def test_nothing_else_is_deleted_or_written():
    async def run():
        async with chores() as (world, store):
            _ = await world.add('other bin', 'bins')
            await complete(world, 'other bin')
            await complete_bin(world)
            _ = await world.add('no predecessor', 'bins')
            _ = await world.add('another predecessor', 'bins', prev_uid='gone')
            _ = await world.add('one-off', None)
            _ = await world.add('not by calcify', 'bins', prev_uid='bin')
            made = {task.uid for task in world.state.tasks() if task.prev_uid == 'bin'} - {'not by calcify'}
            before = await on_the_server(store)

            await reopen(world)

            # `reopen` adds tasks of its own to the list, to tell when the reactor is done
            after = {uid: task for uid, task in (await on_the_server(store)).items() if task.template_id != BARRIER}
            del after['bin']
            assert after == {
                uid: task for uid, task in before.items() if uid not in made | {'bin'} and task.template_id != BARRIER
            }
            assert sorted(store.deletes) == sorted(made)

    asyncio.run(run())


async def _edit(world: World, _store: RefusingStore, task: Task):
    _ = await world.state.change(
        task.list_id, task.uid, lambda held: replace(held, summary='Edited'), if_match=task.etag
    )


async def _edit_elsewhere(world: World, store: RefusingStore, task: Task):
    _ = store.put(replace(task, description='Theirs'))
    await world.sync()


async def _complete(world: World, _store: RefusingStore, task: Task):
    _ = await world.complete(task.uid)


async def _cancel(world: World, _store: RefusingStore, task: Task):
    _ = await world.change(task.uid, status=TaskStatus.CANCELLED)


async def _move(world: World, store: RefusingStore, task: Task):
    store.move(task, ERRANDS.id)
    await world.sync()


async def _postpone(world: World, _store: RefusingStore, task: Task):
    _ = await world.state.change(
        task.list_id, task.uid, lambda held: postponed(held, date(2027, 1, 8), TIMEZONE), if_match=None
    )


@pytest.mark.parametrize(
    'touch',
    [_edit, _edit_elsewhere, _complete, _cancel, _move, _postpone],
    ids=lambda touch: touch.__name__.removeprefix('_'),
)
def test_a_follow_up_that_was_touched_stays(touch: Callable[[World, RefusingStore, Task], Awaitable[None]]):
    async def run():
        async with chores() as (world, store):
            await complete_bin(world)
            await world.sync()
            follow_up, untouched = follow_ups(world)['bins'], follow_ups(world)['other']
            await touch(world, store, follow_up)
            await world.settle()
            touched = world.held(follow_up.uid)
            after_it = [task for task in world.state.tasks() if task.prev_uid == follow_up.uid]

            await reopen(world)

            held = await on_the_server(store)
            assert held[follow_up.uid] == touched
            assert untouched.uid not in held
            assert [held[task.uid] for task in after_it] == after_it
            assert len(after_it) == (2 if touch is _complete else 0)

    asyncio.run(run())


def test_a_follow_up_edited_while_the_copy_is_stale_stays(caplog: pytest.LogCaptureFixture):
    async def run():
        async with chores() as (world, store):
            await complete_bin(world)
            follow_up = follow_ups(world)['bins']
            edited = store.put(replace(follow_up, summary='Theirs'))

            await reopen(world)
            assert (await on_the_server(store))[follow_up.uid] == edited
            assert store.deletes.count(follow_up.uid) == 1

            await world.sync()
            await world.sync()

            assert world.held(follow_up.uid) == edited
            assert store.deletes.count(follow_up.uid) == 1

    asyncio.run(run())
    assert warnings(caplog) == []


def test_a_follow_up_deleted_on_the_server_while_the_copy_is_stale_ends_quietly(caplog: pytest.LogCaptureFixture):
    async def run():
        async with chores() as (world, store):
            await complete_bin(world)
            follow_up = follow_ups(world)['bins']
            store.remove(follow_up.list_id, follow_up.uid)

            await reopen(world)
            await world.sync()
            await world.sync()

            assert follow_up.uid not in await on_the_server(store)
            assert store.deletes.count(follow_up.uid) == 1
            assert follow_ups(world) == {}

    asyncio.run(run())
    assert warnings(caplog) == []


def test_a_follow_up_the_copy_loses_while_its_delete_waits_ends_quietly(caplog: pytest.LogCaptureFixture):
    async def run():
        async with chores() as (world, store):
            await complete_bin(world)
            bins, other = follow_ups(world)['bins'], follow_ups(world)['other']
            _ = store.put(replace(world.held('bin'), status=TaskStatus.NEEDS_ACTION, completed=None))
            store.remove(other.list_id, other.uid)

            # Hold the pass between its two lists: the delete of `other` then waits for the lock of `ERRANDS`.
            store.hold()
            async with asyncio.timeout(LIMIT):
                syncing = asyncio.create_task(world.state.sync())
                _ = await store.waiting.wait()
                store.writing.clear()
                store.release()
                store.hold()
                _ = await store.writing.wait()
                store.release()
                await syncing
            await world.settle()
            await world.sync()

            assert bins.uid not in await on_the_server(store)
            assert store.deletes == [bins.uid]

    asyncio.run(run())
    assert warnings(caplog) == []


@pytest.mark.parametrize(
    ('actions', 'renamers', 'updates'),
    [
        pytest.param((create('other'), UpdateAction('other', RENAME)), 0, 1, id='of the same trigger'),
        pytest.param((create('other'),), 1, 1, id="of another instance's trigger"),
        pytest.param((create('other'), UpdateAction('other', RENAME)), 1, 2, id='two in a row'),
    ],
)
def test_a_follow_up_that_only_an_update_changed_is_deleted(actions: tuple[Action, ...], renamers: int, updates: int):
    async def run():
        async with chores(*actions) as (world, store):
            await complete_bin(world)
            follow_up = follow_ups(world)['other']
            if renamers:
                world.definitions.add(made_from('rename', UpdateAction('other', InstanceChanges(description='New'))))
                await rename_others(world)
            assert store.updates.count(follow_up.uid) == updates

            await reopen(world)

            assert follow_ups(world) == {}

    asyncio.run(run())


def test_a_moved_follow_up_that_a_waiting_update_changed_stays():
    async def run():
        async with chores(create('other')) as (world, store):
            await complete_bin(world)
            uid = follow_ups(world)['other'].uid
            store.down = {uid}
            await rename_others(world)
            store.down.clear()
            store.move(world.held(uid), ERRANDS.id)
            await world.sync()
            assert (world.held(uid).list_id, world.held(uid).summary) == (ERRANDS.id, 'New')

            await reopen(world)

            assert follow_ups(world)['other'].uid == uid
            assert uid not in store.deletes

    asyncio.run(run())


@pytest.mark.parametrize('known', [True, False], ids=['known to the copy', 'refuses the update once'])
def test_an_update_does_not_make_an_edited_follow_up_look_untouched(known: bool):
    async def run():
        async with chores(create('other')) as (world, store):
            await complete_bin(world)
            follow_up = follow_ups(world)['other']
            _ = store.put(replace(follow_up, description='Theirs'))
            if known:
                await world.sync()
            store.updates.clear()

            await rename_others(world)
            assert store.updates.count(follow_up.uid) == (1 if known else 2)
            await reopen(world)

            kept = follow_ups(world)['other']
            assert (kept.summary, kept.description) == ('New', 'Theirs')

    asyncio.run(run())


def test_an_update_that_changes_nothing_leaves_the_follow_up_deletable():
    async def run():
        async with chores(create('other')) as (world, store):
            await complete_bin(world)
            world.definitions.add(made_from('rename', UpdateAction('other', InstanceChanges(summary='other'))))
            follow_up = follow_ups(world)['other']

            await rename_others(world)
            assert follow_up.uid not in store.updates
            await reopen(world)

            assert follow_ups(world) == {}

    asyncio.run(run())


@pytest.mark.parametrize('ran_again', [False, True], ids=['saved past it', 'the trigger ran again'])
def test_follow_ups_made_by_an_earlier_reactor_are_kept(ran_again: bool):
    async def run():
        world, store = await real_world(made_from('other'), made_from('bins', *TWO), checkpoint=EARLIER)
        async with started(world):
            await complete_bin(world)
            if not ran_again:
                await world.sync()
        made = follow_ups(world)
        world.actions = RealActions(world)

        async with started(world):
            await world.settle()
            await reopen(world)

            assert follow_ups(world) == made
            assert store.deletes == []

            await complete(world, completed=LATER)
            assert sorted(str(task.template_id) for task in world.state.tasks() if task.prev_uid == 'bin') == [
                'bins',
                'bins',
                'other',
                'other',
            ]

    asyncio.run(run())


def test_a_follow_up_whose_answer_was_lost_is_kept():
    async def run():
        async with chores() as (world, store):
            _ = await world.add('bin', 'bins')
            store.lost = {'bins'}
            await complete(world)
            await world.sync()

            await reopen(world)

            assert list(follow_ups(world)) == ['bins']

    asyncio.run(run())


def test_a_follow_up_whose_create_ended_in_a_conflict_is_kept():
    async def run():
        async with chores() as (world, store):
            _ = await world.add('bin', 'bins')
            theirs = store.put(Task(CHORES.id, BIN_FIRST, '', 'Theirs', template_id='bins', prev_uid='bin'))
            await complete(world)
            await world.sync()

            await reopen(world)

            assert follow_ups(world) == {'bins': theirs}

    asyncio.run(run())


@pytest.mark.parametrize('completed', [NOON, LATER], ids=['the same time', 'another time'])
def test_completing_again_makes_follow_ups_that_can_be_taken_back(completed: datetime):
    async def run():
        async with chores() as (world, _):
            await complete_bin(world)
            first = {task.uid for task in follow_ups(world).values()}
            await reopen(world)

            await complete(world, completed=completed)
            second = {task.uid for task in follow_ups(world).values()}
            assert len(second) == 2
            assert (second == first) == (completed == NOON)
            await reopen(world)

            assert follow_ups(world) == {}

    asyncio.run(run())


@pytest.mark.parametrize('answer_lost', [False, True], ids=['nothing deleted', 'the answer lost'])
def test_a_delete_that_fails_is_made_at_the_next_pass(answer_lost: bool, caplog: pytest.LogCaptureFixture):
    async def run():
        async with chores() as (world, store):
            await complete_bin(world)
            await world.sync()
            follow_up = follow_ups(world)['bins']
            if answer_lost:
                store.lost_deletes = {follow_up.uid}
            else:
                store.down_deletes = {follow_up.uid}

            await reopen(world)
            assert 'other' not in follow_ups(world)
            store.down_deletes.clear()
            world.checkpoint.saves.clear()
            await world.sync()

            assert follow_ups(world) == {}
            assert follow_up.uid not in await on_the_server(store)
            assert store.deletes.count(follow_up.uid) == (1 if answer_lost else 2)
            assert world.checkpoint.saves == [SAVED]

    asyncio.run(run())
    # only that the delete failed and waits
    assert len(warnings(caplog)) == 1


def test_a_waiting_delete_does_not_hold_the_checkpoint_back():
    async def run():
        async with chores() as (world, store):
            await complete_bin(world)
            store.down_deletes = {follow_ups(world)['bins'].uid}
            await reopen(world)

            await world.sync()

            assert world.checkpoint.saves == [SAVED]

    asyncio.run(run())


@pytest.mark.parametrize('completed', [NOON, None], ids=['with a time', 'without a time'])
def test_a_waiting_delete_is_skipped_when_completed_again_with_the_same_completion(completed: datetime | None):
    async def run():
        async with chores(create('bins')) as (world, store):
            _ = await world.add('bin', 'bins')
            await complete(world, completed=completed)
            follow_up = follow_ups(world)['bins']
            store.down_deletes = {follow_up.uid}
            await reopen(world)

            await complete(world, completed=completed)
            store.down_deletes.clear()
            await world.sync()
            assert follow_ups(world) == {'bins': follow_up}
            assert store.deletes == [follow_up.uid]

            await reopen(world)
            assert follow_ups(world) == {}

    asyncio.run(run())


def test_a_waiting_delete_still_runs_when_completed_again_at_another_time():
    async def run():
        async with chores(create('bins')) as (world, store):
            await complete_bin(world)
            old = follow_ups(world)['bins']
            store.down_deletes = {old.uid}
            await reopen(world)

            await complete(world, completed=LATER)
            store.down_deletes.clear()
            await world.sync()

            assert follow_ups(world)['bins'].uid != old.uid

    asyncio.run(run())


def test_a_change_while_the_delete_waits_keeps_an_edit_but_not_an_update():
    async def run():
        async with chores() as (world, store):
            await complete_bin(world)
            edited, updated = follow_ups(world)['bins'], follow_ups(world)['other']
            store.down_deletes = {edited.uid, updated.uid}
            await reopen(world)

            _ = await world.change(edited.uid, summary='Edited')
            await rename_others(world)
            assert world.held(updated.uid).summary == 'New'
            store.down_deletes.clear()
            await world.sync()

            assert [task.summary for task in follow_ups(world).values()] == ['Edited']

    asyncio.run(run())


def test_a_create_that_waits_is_never_made():
    async def run():
        async with chores() as (world, store):
            store.refusals['other'] = StoreError('down')
            await complete_bin(world)
            await reopen(world)
            store.refusals.clear()
            store.creates.clear()

            await world.sync()

            assert 'other' not in store.creates
            assert follow_ups(world) == {}

    asyncio.run(run())


def test_a_completion_and_its_undoing_both_in_the_queue_leave_nothing():
    async def run():
        async with chores() as (world, store):
            _ = await world.add('bin', 'bins')
            await world.settle()
            store.creates.clear()

            _ = await world.complete('bin')
            _ = await world.reopen('bin')
            await world.settle()

            assert sorted(map(str, store.creates)) == ['barrier', 'bins', 'other']
            assert follow_ups(world) == {}

    asyncio.run(run())


async def _template_gone(world: World):
    del world.definitions.templates['bins']
    _ = await world.reopen('bin')


async def _template_lost(world: World):
    _ = await world.change('bin', status=TaskStatus.NEEDS_ACTION, completed=None, template_id=None)


async def _cancelled(world: World):
    _ = await world.change('bin', status=TaskStatus.CANCELLED)


async def _cancelled_and_reopened(world: World):
    await _cancelled(world)
    _ = await world.reopen('bin')


async def _one_off(world: World):
    _ = await world.add('one-off', None)
    _ = await world.complete('one-off')
    _ = await world.reopen('one-off')


@pytest.mark.parametrize(
    'change',
    [_template_gone, _template_lost, _cancelled, _cancelled_and_reopened, _one_off],
    ids=lambda change: change.__name__.removeprefix('_'),
)
def test_what_deletes_nothing(change: Callable[[World], Awaitable[None]]):
    async def run():
        async with chores() as (world, store):
            await complete_bin(world)
            made = follow_ups(world)

            await change(world)
            await world.settle()

            assert follow_ups(world) == made
            assert store.deletes == []

    asyncio.run(run())


def test_un_completing_does_not_undo_an_update():
    async def run():
        async with chores() as (world, _):
            _ = await world.add('there', 'other')
            await rename_others(world)

            await reopen(world, 'renamer')

            assert world.held('there').summary == 'New'

    asyncio.run(run())


def test_un_completing_a_one_time_instance_deletes_nothing():
    async def run():
        async with chores() as (world, store):
            _ = await world.add('once', 'bins', one_time=True)
            await complete(world, 'once')
            # what an un-completing of an ordinary instance would delete
            follower = await kept_instance(world, 'once')

            await reopen(world, 'once')

            assert world.held('kept') == follower
            assert store.deletes == []

    asyncio.run(run())


async def kept_instance(world: World, prev_uid: TaskUid = 'bin') -> Task:
    """An open instance of ``other`` after ``prev_uid``, whose ETag is kept though no completion made it."""
    made = await world.add('kept', 'other', prev_uid=prev_uid)
    world.kept_etags.keep(made)
    return made


def test_a_kept_instance_that_no_completion_made_stays_and_calcifys_writes_move_it_on():
    async def run():
        async with chores() as (world, store):
            await complete_bin(world)
            made = await kept_instance(world)

            await rename_others(world)
            updated = world.held(made.uid)
            assert updated.etag != made.etag
            assert world.kept_etags.is_untouched(updated)

            other = world.definitions.templates['other']
            world.edit(replace(other, description='Edited', apply_edits_to_open_instances=True))
            await world.settle()
            rewritten = world.held(made.uid)
            assert rewritten.etag != updated.etag
            assert world.kept_etags.is_untouched(rewritten)

            await reopen(world)

            assert follow_ups(world) == {'other': rewritten}
            assert made.uid not in store.deletes

    asyncio.run(run())


def test_an_update_does_not_make_an_edited_kept_instance_look_untouched():
    async def run():
        async with chores() as (world, store):
            made = await kept_instance(world)
            _ = store.put(replace(made, description='Theirs'))
            await world.sync()

            await rename_others(world)

            updated = world.held(made.uid)
            assert updated.summary == 'New'
            assert not world.kept_etags.is_untouched(updated)

    asyncio.run(run())


def test_an_error_while_the_deletes_are_worked_out_does_not_stop_the_next_change(caplog: pytest.LogCaptureFixture):
    async def run():
        async with chores() as (world, _):
            await complete_bin(world)
            world.definitions.unreadable = {'bins'}
            await reopen(world)

            _ = await world.add('there', 'other')
            await rename_others(world)

            assert world.held('there').summary == 'New'

    asyncio.run(run())
    assert [record.exc_info is not None for record in caplog.records if record.levelno >= logging.ERROR] == [True]


def test_log_lines_of_deletes_hold_none_of_the_task_text(caplog: pytest.LogCaptureFixture):
    secrets = ('Secret title', 'Secret note', 'secret-tag', 'secret-member')

    async def run():
        title, note, tag, member = secrets
        secret = replace(
            made_from('other'), summary=title, description=note, categories=(tag,), assignee=FixedAssignee(member)
        )
        world, store = await real_world(secret, made_from('bins', create('other')))
        world.definitions.household = (Member(member, member),)
        async with started(world):
            await complete_bin(world, summary=title, description=note, categories=(tag,), assignee=member)
            follow_up = follow_ups(world)['other']
            store.down_deletes = {follow_up.uid}
            await reopen(world)
            store.down_deletes.clear()
            await world.sync()

    caplog.set_level(logging.DEBUG, logger='calcify')
    asyncio.run(run())
    assert 'the delete of task' in caplog.text
    assert [secret for secret in secrets if secret in caplog.text] == []
