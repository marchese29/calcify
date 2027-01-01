"""The reactor applies template edits as they are told, between the task changes, on a real local copy."""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest

from calcify.api.template_catalog import MAX_PENDING_TEMPLATE_CHANGES
from calcify.model.changes import TemplateAdded, TemplateChange, TemplateDeleted, TemplateStarted, TemplateUpdated
from calcify.model.duration import CalendarDuration
from calcify.model.tasks import Task, TaskStatus, TaskUid
from calcify.model.templates import (
    AfterCompletionSchedule,
    CalendarSchedule,
    DueWindow,
    FixedAssignee,
    InstanceChanges,
    NoDeadline,
    RotationAssignee,
    SameDay,
    Template,
    UpdateAction,
)
from calcify.reactor import COUNT_APART, MAX_TRIES
from calcify.state import MAX_PENDING_CHANGES
from tests.reactor.helpers import (
    EARLIER,
    LIMIT,
    NOON,
    SAVED,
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

BINS = made_from('bins', create('bins'))
RENAMED = replace(BINS, summary='New')

OTHER = made_from('other')
RENAMED_OTHER = replace(OTHER, summary='New')


async def bins_world() -> tuple[World, RefusingStore]:
    return await real_world(BINS)


def title(world: World, uid: TaskUid) -> str:
    return world.held(uid).summary


def updates(store: RefusingStore, uid: TaskUid) -> int:
    return store.updates.count(uid)


async def reached(store: RefusingStore):
    async with asyncio.timeout(LIMIT):
        _ = await store.reached.wait()


async def idle():
    """Give the reactor the time to do what it should not."""
    await asyncio.sleep(0.05)


def test_an_edit_rewrites_the_open_instances_without_a_sync():
    async def run():
        world, store = await bins_world()
        async with started(world):
            _ = await world.add('here', 'bins')
            _ = await world.add('there', 'bins')

            world.edit(RENAMED)
            await world.settle()

            assert [title(world, 'here'), title(world, 'there')] == ['New', 'New']
            assert (updates(store, 'here'), updates(store, 'there')) == (1, 1)

    asyncio.run(run())


@pytest.mark.parametrize(
    'told',
    [
        pytest.param(TemplateAdded(RENAMED), id='added'),
        pytest.param(TemplateDeleted(RENAMED), id='deleted'),
        pytest.param(TemplateStarted(RENAMED), id='given its first date'),
        pytest.param(
            TemplateUpdated(BINS, RENAMED, NOON, change_open_instances=False), id='an edit not for open instances'
        ),
    ],
)
def test_what_writes_nothing(told: TemplateChange):
    async def run():
        world, store = await bins_world()
        async with started(world):
            _ = await world.add('one', 'bins')

            world.templates.tell(told)
            await world.settle()

            assert updates(store, 'one') == 0

    asyncio.run(run())


def test_an_edit_waits_for_a_trigger_and_reaches_what_it_made():
    async def run():
        world, store = await bins_world()
        async with started(world):
            _ = await world.add('open', 'bins')
            _ = await world.add('bin', 'bins')
            store.stuck = {'bins'}
            _ = await world.complete('bin')
            await reached(store)

            world.edit(RENAMED)
            await idle()
            assert updates(store, 'open') == 0

            store.let_go.set()
            await world.settle()

            assert title(world, 'open') == 'New'
            assert follow_ups(world)['bins'].summary == 'New'

    asyncio.run(run())


def test_a_completion_waits_for_an_edit():
    async def run():
        world, store = await real_world(OTHER, made_from('bins', create('bins')))
        async with started(world):
            _ = await world.state.create(replace(await world.add('one', 'other'), list_id=ERRANDS.id, uid='held'))
            _ = await world.add('bin', 'bins')
            store.held = {'held'}
            world.edit(RENAMED_OTHER)
            await reached(store)

            _ = await world.complete('bin')
            await idle()
            assert follow_ups(world) == {}

            store.let_go.set()
            await world.settle()

            assert list(follow_ups(world)) == ['bins']

    asyncio.run(run())


def test_an_edit_made_during_the_catch_up_waits_for_it():
    async def run():
        world, store = await bins_world()
        _ = await world.add('open', 'bins')
        _ = await world.add('bin', 'bins', status=TaskStatus.COMPLETED, completed=NOON)
        store.stuck = {'bins'}

        async with started(world):
            await reached(store)

            world.edit(RENAMED)
            await idle()
            assert updates(store, 'open') == 0

            store.let_go.set()
            await world.settle()

            assert title(world, 'open') == 'New'
            assert follow_ups(world)['bins'].summary == 'New'

    asyncio.run(run())


@pytest.mark.parametrize('succeeds', [True, False], ids=['succeeds', 'fails again'])
def test_a_write_that_fails_is_tried_once_at_the_next_pass(succeeds: bool):
    async def run():
        world, store = await bins_world()
        async with started(world):
            _ = await world.add('one', 'bins')
            _ = await world.add('two', 'bins')
            store.down = {'one'}
            world.edit(RENAMED)
            await world.settle()
            assert [title(world, 'one'), title(world, 'two')] == ['one', 'New']

            if succeeds:
                store.down.clear()
            await world.sync()

            assert title(world, 'one') == ('New' if succeeds else 'one')
            assert (updates(store, 'one'), updates(store, 'two')) == (2, 1)
            assert world.checkpoint.saves == [SAVED]

    asyncio.run(run())


def test_a_waiting_edit_of_a_template_edited_again_ends_with_the_newest_values():
    async def run():
        world, store = await bins_world()
        async with started(world):
            _ = await world.add('one', 'bins')
            store.down = {'one'}
            world.edit(RENAMED)
            await world.settle()

            store.down.clear()
            world.edit(replace(RENAMED, summary='Newer'))
            await world.sync()
            await world.sync()

            assert title(world, 'one') == 'Newer'
            assert updates(store, 'one') == 2

    asyncio.run(run())


def test_a_waiting_edit_of_a_template_since_deleted_is_dropped(caplog: pytest.LogCaptureFixture):
    async def run():
        world, store = await bins_world()
        async with started(world):
            _ = await world.add('one', 'bins')
            store.down = {'one'}
            world.edit(RENAMED)
            await world.settle()

            store.down.clear()
            del world.definitions.templates['bins']
            world.templates.tell(TemplateDeleted(RENAMED))
            await world.sync()
            await world.sync()

            assert title(world, 'one') == 'one'
            assert updates(store, 'one') == 1

    asyncio.run(run())
    assert ['dropped' in message for message in warnings(caplog)] == [False, True]


def test_an_edit_that_keeps_failing_is_given_up(caplog: pytest.LogCaptureFixture):
    async def run():
        world, store = await bins_world()
        async with started(world):
            _ = await world.add('one', 'bins')
            store.down = {'one'}
            world.edit(RENAMED)

            for _ in range(MAX_TRIES + 1):
                world.began += COUNT_APART
                await world.sync()

            assert updates(store, 'one') == 1 + MAX_TRIES

    asyncio.run(run())
    [error] = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert error.getMessage().startswith('gave up on the rewrite')


DATED = made_from('bins', due_rule=SameDay())
"""``bins``, whose instances are due the day they are for."""
FRIDAYS = replace(DATED, schedule=CalendarSchedule('FREQ=WEEKLY;BYDAY=FR', date(2026, 1, 2)))
TUESDAYS = replace(DATED, schedule=CalendarSchedule('FREQ=WEEKLY;BYDAY=TU', date(2026, 1, 6)))
NEXT_FRIDAY = date(2027, 1, 1)
NEXT_TUESDAY = date(2027, 1, 5)
"""Each from ``NOON``, a Wednesday."""
OLD_DUE = date(2027, 2, 1)
RETITLED = replace(DATED, summary='New')
NOTED = replace(RETITLED, description='Notes')


@asynccontextmanager
async def waiting(*edits: Template, before: Template = DATED) -> AsyncGenerator[tuple[World, RefusingStore]]:
    """A running world where ``edits`` of ``before`` are made while instance ``one`` can't be written."""
    world, store = await real_world(before)
    async with started(world):
        _ = await world.add('one', 'bins', due=OLD_DUE)
        store.down = {'one'}
        for edit in edits:
            world.edit(edit)
            await world.settle()
        yield world, store


def written(world: World) -> tuple[str, str | None, date | None]:
    task = world.held('one')
    assert not isinstance(task.due, datetime)
    return task.summary, task.description, task.due


async def server_copy(store: RefusingStore, uid: TaskUid) -> Task:
    return next(task for task in (await store.load(CHORES.id)).tasks if task.uid == uid)


def test_a_try_a_day_later_writes_the_date_of_the_day_the_edit_was_handled():
    async def run():
        schedule = replace(DATED, schedule=AfterCompletionSchedule(CalendarDuration(days=3)))
        async with waiting(schedule) as (world, store):
            world.now = NOON + timedelta(days=1)
            store.down.clear()
            await world.sync()

            assert written(world) == ('one', None, date(2026, 12, 30))

    asyncio.run(run())


def test_a_try_after_a_lost_answer_writes_nothing_more():
    async def run():
        world, store = await real_world(DATED)
        async with started(world):
            _ = await world.add('one', 'bins', due=OLD_DUE)
            store.lost_updates = {'one'}
            world.edit(FRIDAYS)
            await world.settle()
            assert world.reactor.step_waits
            stored = await server_copy(store, 'one')

            await world.sync()

            assert not world.reactor.step_waits
            assert written(world) == ('one', None, NEXT_FRIDAY)
            # the ETag included, so the server took no further write
            assert await server_copy(store, 'one') == stored

    asyncio.run(run())


@pytest.mark.parametrize(
    ('edits', 'expected'),
    [
        pytest.param((RETITLED, NOTED), ('New', 'Notes', OLD_DUE), id='the title, then the notes'),
        pytest.param(
            (FRIDAYS, replace(FRIDAYS, summary='New')), ('New', None, NEXT_FRIDAY), id='the schedule, then the title'
        ),
        pytest.param((FRIDAYS, TUESDAYS), ('one', None, NEXT_TUESDAY), id='the schedule twice'),
    ],
)
def test_a_second_edit_merges_with_the_waiting_write(
    edits: tuple[Template, Template], expected: tuple[str, str | None, date]
):
    async def run():
        async with waiting(*edits) as (world, store):
            tries = updates(store, 'one')
            await world.sync()
            # one write waits
            assert updates(store, 'one') == tries + 1

            store.down.clear()
            await world.sync()
            assert written(world) == expected
            assert not world.reactor.step_waits

            tries = updates(store, 'one')
            await world.sync()
            assert (written(world), updates(store, 'one')) == (expected, tries)

    asyncio.run(run())


def test_the_merged_write_has_all_its_tries():
    async def run():
        async with waiting(RETITLED) as (world, _):
            for _ in range(MAX_TRIES - 1):
                world.began += COUNT_APART
                await world.sync()
            world.edit(NOTED)
            await world.settle()

            for _ in range(MAX_TRIES - 1):
                world.began += COUNT_APART
                await world.sync()
            assert world.reactor.step_waits

            world.began += COUNT_APART
            await world.sync()
            assert not world.reactor.step_waits

    asyncio.run(run())


@pytest.mark.parametrize(
    ('second', 'change_open_instances'),
    [
        pytest.param(TUESDAYS, False, id='that reaches no instance'),
        pytest.param(RENAMED_OTHER, True, id='of another template'),
    ],
)
def test_a_waiting_write_is_left_as_it_is_by_an_edit(second: Template, change_open_instances: bool):
    async def run():
        async with waiting(FRIDAYS) as (world, store):
            world.definitions.add(OTHER)
            world.edit(second, change_open_instances=change_open_instances)
            await world.settle()

            store.down.clear()
            await world.sync()

            assert written(world) == ('one', None, NEXT_FRIDAY)

    asyncio.run(run())


@pytest.mark.parametrize(
    ('reaching', 'expected'),
    [
        pytest.param((True, False), ('New', None, OLD_DUE), id='the first edit reaches it'),
        pytest.param((False, True), ('one', 'Notes', OLD_DUE), id='the second edit reaches it'),
    ],
)
def test_only_what_an_edit_for_open_instances_changed_arrives(
    reaching: tuple[bool, bool], expected: tuple[str, str | None, date]
):
    async def run():
        world, _ = await real_world(DATED)
        async with started(world):
            _ = await world.add('one', 'bins', due=OLD_DUE)

            for edit, change_open_instances in zip((RETITLED, NOTED), reaching, strict=True):
                world.edit(edit, change_open_instances=change_open_instances)
            await world.settle()

            assert written(world) == expected

    asyncio.run(run())


@pytest.mark.parametrize(
    ('first', 'expected'),
    [
        pytest.param(replace(FRIDAYS, summary='New'), ('Later', None, NEXT_FRIDAY), id='of the title and schedule'),
        pytest.param(FRIDAYS, ('one', None, NEXT_FRIDAY), id='of the schedule'),
    ],
)
def test_a_waiting_write_keeps_its_fields_and_date_through_an_edit_not_for_open_instances(
    first: Template, expected: tuple[str, str | None, date]
):
    async def run():
        async with waiting(first) as (world, store):
            later = replace(first, summary='Later', due_rule=DueWindow(CalendarDuration(days=7)))
            world.edit(later, change_open_instances=False)
            await world.settle()

            store.down.clear()
            await world.sync()

            # the title as the template then has it, if the write has the title
            assert written(world) == expected

    asyncio.run(run())


FOR_A = replace(DATED, assignee=FixedAssignee('a'))


@pytest.mark.parametrize(
    'edits',
    [
        pytest.param((RETITLED, replace(RETITLED, assignee=FixedAssignee('a'))), id='the title, then the rule'),
        pytest.param((FOR_A, replace(FOR_A, summary='New')), id='the rule, then the title'),
    ],
)
def test_an_edit_of_the_rule_merges_with_a_waiting_write(edits: tuple[Template, Template]):
    async def run():
        async with waiting(*edits) as (world, store):
            store.down.clear()
            tries = updates(store, 'one')
            await world.sync()

            assert (world.held('one').summary, world.held('one').assignee) == ('New', 'a')
            assert updates(store, 'one') == tries + 1
            assert not world.reactor.step_waits

    asyncio.run(run())


@pytest.mark.parametrize('answer_lost', [False, True], ids=['a failed write', 'a lost answer'])
def test_a_retried_write_gives_the_same_turn(answer_lost: bool):
    rotating = replace(DATED, assignee=RotationAssignee(('a', 'b', 'c')))

    async def run():
        world, store = await real_world(DATED)
        async with started(world):
            _ = await world.add('one', 'bins')
            _ = await world.add('two', 'bins', prev_uid='one')
            if answer_lost:
                store.lost_updates = {'one'}
            else:
                store.down = {'one'}
            world.edit(rotating)
            await world.settle()
            assert world.reactor.step_waits
            assert world.held('two').assignee == 'b'
            stored = await server_copy(store, 'one')

            store.down.clear()
            await world.sync()

            assert not world.reactor.step_waits
            assert (world.held('one').assignee, world.held('two').assignee) == ('a', 'b')
            if answer_lost:
                # the ETag included, so the server took no further write
                assert await server_copy(store, 'one') == stored

    asyncio.run(run())


def test_a_second_edit_merges_after_the_instance_moved_list():
    async def run():
        async with waiting(FRIDAYS) as (world, store):
            store.move(world.held('one'), ERRANDS.id)
            await world.sync()
            assert world.held('one').list_id == ERRANDS.id

            world.edit(replace(FRIDAYS, summary='New'))
            await world.settle()
            tries = updates(store, 'one')
            await world.sync()
            # one write waits
            assert updates(store, 'one') == tries + 1

            store.down.clear()
            await world.sync()

            assert written(world) == ('New', None, NEXT_FRIDAY)
            assert not world.reactor.step_waits

    asyncio.run(run())


def test_a_second_edit_takes_the_place_of_both_writes_of_an_instance_once_held_twice():
    async def run():
        world, store = await real_world(DATED)
        async with started(world):
            _ = await world.add('one', 'bins', due=OLD_DUE)
            _ = await world.add('one', 'bins', due=OLD_DUE, list_id=ERRANDS.id)
            store.down = {'one'}
            world.edit(FRIDAYS)
            await world.settle()
            store.remove(CHORES.id, 'one')
            await world.sync()

            world.edit(TUESDAYS)
            await world.settle()
            tries = updates(store, 'one')
            await world.sync()
            # one write waits
            assert updates(store, 'one') == tries + 1

            store.down.clear()
            await world.sync()
            assert written(world) == ('one', None, NEXT_TUESDAY)

            tries = updates(store, 'one')
            await world.sync()
            assert (written(world), updates(store, 'one')) == (('one', None, NEXT_TUESDAY), tries)

    asyncio.run(run())


def test_a_failed_write_leaves_the_first_date_and_the_due_date_for_the_next_try():
    undated = replace(DATED, schedule=CalendarSchedule('FREQ=WEEKLY;BYDAY=FR', None))
    first_dated = replace(DATED, schedule=CalendarSchedule('FREQ=WEEKLY;BYDAY=FR', NEXT_FRIDAY))

    async def run():
        async with waiting(undated) as (world, store):
            assert world.definitions.templates['bins'] == first_dated

            # worked out again from this day, both dates would be later
            world.now = NOON + timedelta(days=14)
            tries = updates(store, 'one')
            await world.sync()
            assert updates(store, 'one') == tries + 1
            store.down.clear()
            await world.sync()

            assert written(world) == ('one', None, NEXT_FRIDAY)
            assert world.definitions.templates['bins'] == first_dated
            assert world.definitions.started == [first_dated]

    asyncio.run(run())


def test_after_a_write_is_given_up_the_next_edit_starts_from_the_instance():
    async def run():
        async with waiting(replace(FRIDAYS, summary='New')) as (world, store):
            for _ in range(MAX_TRIES):
                world.began += COUNT_APART
                await world.sync()
            assert not world.reactor.step_waits

            store.down.clear()
            world.edit(replace(FRIDAYS, summary='New', description='Notes'))
            await world.settle()

            assert written(world) == ('one', 'Notes', OLD_DUE)

    asyncio.run(run())


TENTH = replace(DATED, schedule=CalendarSchedule('FREQ=MONTHLY;BYMONTHDAY=10', date(2035, 1, 1)))
"""``bins`` on the 10th of each month."""


def windowed(days: int) -> Template:
    return replace(TENTH, due_rule=DueWindow(CalendarDuration(days=days)))


@pytest.mark.parametrize(
    ('first', 'second', 'answer_lost', 'expected'),
    [
        pytest.param(windowed(7), None, True, date(2035, 1, 17), id='one edit, its answer lost'),
        pytest.param(windowed(7), windowed(14), False, date(2035, 1, 24), id='two edits'),
        pytest.param(windowed(7), windowed(14), True, date(2035, 1, 24), id='two edits, an answer lost'),
        pytest.param(
            replace(TENTH, due_rule=NoDeadline()),
            windowed(7),
            False,
            date(2035, 1, 17),
            id='the deadline taken away, then a window',
        ),
    ],
)
def test_a_window_is_added_once_however_the_writes_go(
    first: Template, second: Template | None, answer_lost: bool, expected: date
):
    async def run():
        world, store = await real_world(TENTH)
        async with started(world):
            _ = await world.add('one', 'bins', due=date(2035, 1, 10))
            if answer_lost:
                store.lost_updates = {'one'}
            else:
                store.down = {'one'}
            world.edit(first)
            await world.settle()
            assert world.reactor.step_waits

            if second is not None:
                world.edit(second)
                await world.settle()
            store.down.clear()
            await world.sync()
            await world.sync()

            assert not world.reactor.step_waits
            assert world.held('one').due == expected

    asyncio.run(run())


def test_a_schedule_edit_leaves_the_waiting_write_of_a_one_time_instance_alone():
    on_the_20th = CalendarSchedule('FREQ=MONTHLY;BYMONTHDAY=20', date(2035, 1, 1))

    async def run():
        world, store = await real_world(TENTH)
        async with started(world):
            _ = await world.add('one', 'bins', due=date(2035, 1, 10), one_time=True)
            store.down = {'one'}
            world.edit(windowed(7))
            await world.settle()
            tries = updates(store, 'one')

            world.edit(replace(windowed(7), schedule=on_the_20th))
            await world.settle()
            # a write that took its place would have had its first try
            assert updates(store, 'one') == tries
            await world.sync()
            assert updates(store, 'one') == tries + 1

            store.down.clear()
            await world.sync()
            assert world.held('one').due == date(2035, 1, 17)
            assert not world.reactor.step_waits

            # with no write waiting
            tries = updates(store, 'one')
            world.edit(windowed(7))
            await world.settle()
            assert updates(store, 'one') == tries

    asyncio.run(run())


@pytest.mark.parametrize('waits', [windowed(14), TENTH], ids=['on a day with the time', 'on the day that skips it'])
def test_a_time_the_clocks_skip_on_the_schedule_date_is_not_lost(waits: Template):
    # a week after the 11th, when the clocks skip 02:30
    due = datetime(2035, 3, 18, 2, 30, tzinfo=TIMEZONE)

    async def run():
        world, store = await real_world(windowed(7))
        async with started(world):
            _ = await world.add('one', 'bins', due=due)
            store.down = {'one'}
            world.edit(waits)
            await world.settle()

            world.edit(windowed(8))
            await world.settle()
            store.down.clear()
            await world.sync()

            assert world.held('one').due == datetime(2035, 3, 19, 2, 30, tzinfo=TIMEZONE)

    asyncio.run(run())


async def made_follow_up(world: World) -> TaskUid:
    """Complete an instance of ``bins``, and return what it made of ``other``."""
    await complete_bin(world)
    return follow_ups(world)['other'].uid


def add_priority_update(world: World):
    world.definitions.add(made_from('prioritizing', UpdateAction('other', InstanceChanges(priority=5))))


async def run_update(world: World):
    _ = await world.add('prioritizer', 'prioritizing')
    _ = await world.complete('prioritizer')
    await world.settle()


async def reopen_bin(world: World):
    _ = await world.reopen('bin')
    await world.settle()


@pytest.mark.parametrize('changes', [('edit',), ('edit', 'update'), ('update', 'edit')], ids='-'.join)
def test_reopening_deletes_a_follow_up_that_only_calcify_changed(changes: tuple[str, ...]):
    async def run():
        world, _ = await real_world(OTHER, made_from('bins', create('other')))
        add_priority_update(world)
        async with started(world):
            made = await made_follow_up(world)
            for change in changes:
                if change == 'edit':
                    world.edit(RENAMED_OTHER)
                    await world.settle()
                else:
                    await run_update(world)
            assert world.held(made).summary == 'New'
            assert world.held(made).priority == (5 if 'update' in changes else 0)

            await reopen_bin(world)

            assert follow_ups(world) == {}

    asyncio.run(run())


@pytest.mark.parametrize('seen', [True, False], ids=['before the edit', 'refusing the first write'])
def test_reopening_keeps_a_follow_up_that_a_person_edited(seen: bool):
    async def run():
        world, store = await real_world(OTHER, made_from('bins', create('other')))
        async with started(world):
            made = await made_follow_up(world)
            _ = store.put(replace(world.held(made), start=date(2026, 12, 1)))
            if seen:
                await world.sync()

            world.edit(RENAMED_OTHER)
            await world.settle()
            assert world.held(made).summary == 'New'
            assert updates(store, made) == (1 if seen else 2)

            await reopen_bin(world)

            assert follow_ups(world)['other'].uid == made

    asyncio.run(run())


def test_a_completion_after_an_edit_follows_the_edited_template():
    async def run():
        world, _ = await bins_world()
        async with started(world):
            _ = await world.add('bin', 'bins')
            schedule = AfterCompletionSchedule(CalendarDuration(days=3))
            world.edit(replace(RENAMED, schedule=schedule, due_rule=SameDay()))
            await world.settle()

            _ = await world.complete('bin')
            await world.settle()

            made = follow_ups(world)['bins']
            assert (made.summary, made.due) == ('New', date(2027, 1, 2))

    asyncio.run(run())


def test_after_falling_behind_the_edits_the_next_is_applied(caplog: pytest.LogCaptureFixture):
    async def run():
        world, store = await real_world(OTHER, made_from('bins', create('bins')), checkpoint=EARLIER)
        async with started(world):
            await complete_bin(world)
            made = follow_ups(world)['bins']
            await world.state.delete(made.list_id, made.uid, if_match=made.etag)
            _ = await world.add('one', 'other')
            store.held = {'one'}
            world.edit(RENAMED_OTHER)
            await reached(store)

            world.templates.subscribed.clear()
            for _ in range(MAX_PENDING_TEMPLATE_CHANGES + 1):
                world.templates.tell(TemplateAdded(OTHER))
            store.let_go.set()
            async with asyncio.timeout(LIMIT):
                _ = await world.templates.subscribed.wait()
            world.edit(replace(RENAMED_OTHER, summary='Newer'))
            await world.settle()

            assert title(world, 'one') == 'Newer'
            assert store.creates.count('bins') == 2  # the instance, and what its one trigger made
            assert follow_ups(world) == {}

    asyncio.run(run())
    assert ['fell behind' in message for message in warnings(caplog)] == [True]


def test_after_falling_behind_the_tasks_an_edit_is_still_applied():
    async def run():
        world, store = await real_world(OTHER)
        async with started(world):
            _ = await world.state.create(replace(await world.add('one', 'other'), list_id=ERRANDS.id, uid='held'))
            _ = await world.add('noise', None)
            store.held = {'held'}
            world.edit(RENAMED_OTHER)
            await reached(store)

            world.subscribed.clear()
            for number in range(MAX_PENDING_CHANGES + 2):
                _ = await world.change('noise', summary=str(number))
            store.let_go.set()
            await world.wait_until_subscribed()
            world.edit(replace(RENAMED_OTHER, summary='Newer'))
            await world.settle()

            assert title(world, 'held') == 'Newer'

    asyncio.run(run())


def test_an_edit_that_cannot_be_worked_out_is_logged_and_the_next_work(caplog: pytest.LogCaptureFixture):
    texts = ('Secret title', 'Secret note', 'secret-tag')

    async def run():
        name, note, tag = texts
        secret = replace(BINS, summary=name, description=note, categories=(tag,))
        world, _ = await real_world(secret, OTHER)
        world.actions.broken = {'bins'}
        async with started(world):
            _ = await world.add('one', 'other')

            world.edit(replace(secret, priority=1))
            world.edit(RENAMED_OTHER)
            await world.settle()
            assert title(world, 'one') == 'New'

            _ = await world.add('bin', 'bins')
            _ = await world.complete('bin')
            await world.settle()
            assert list(follow_ups(world)) == ['bins']

    asyncio.run(run())
    [error] = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert "'bins'" in error.getMessage()
    assert [text for text in texts if text in caplog.text] == []


def test_cancelling_during_the_write_of_an_edit_ends_both_subscriptions():
    async def run():
        world, store = await bins_world()
        running = world.start()
        await world.wait_until_subscribed()
        _ = await world.add('one', 'bins')
        store.held = {'one'}
        world.edit(RENAMED)
        await reached(store)

        _ = running.cancel()
        async with asyncio.timeout(LIMIT):
            with pytest.raises(asyncio.CancelledError):
                await running
            assert world.subscription is not None
            with pytest.raises(StopAsyncIteration):
                _ = await anext(world.subscription.changes)
        assert world.templates.subscribers == set()
        assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(run())


@pytest.mark.parametrize(
    ('failure', 'message'),
    [
        ('unloadable', 'the database is broken'),
        ('unsavable', 'the disk is full'),
        ('unsubscribable', 'the templates cannot be read'),
    ],
)
def test_a_start_that_fails_raises_the_error_and_leaves_nothing_running(failure: str, message: str):
    async def run():
        world, _ = await real_world(checkpoint=None)
        setattr(world.templates if failure == 'unsubscribable' else world.checkpoint, failure, True)

        async with asyncio.timeout(LIMIT):
            with pytest.raises(RuntimeError, match=message):
                await world.start()
        assert world.templates.subscribers == set()
        if world.subscription is not None:
            with pytest.raises(StopAsyncIteration):
                _ = await anext(world.subscription.changes)
        assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(run())
