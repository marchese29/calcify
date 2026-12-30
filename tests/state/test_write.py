"""Creating, changing and deleting tasks through the local copy."""

import asyncio
import logging
from collections.abc import Callable, Coroutine
from dataclasses import replace
from itertools import pairwise

import pytest

from calcify.model.assignment import UnknownMember
from calcify.model.changes import TaskAdded, TaskDeleted, TaskUpdated
from calcify.model.ports import Conflict, NotFound, StoreError, TaskFeed, TaskWriter, UnwritableTask, WrongStatus
from calcify.model.tasks import ETag, ListId, Task, TaskStatus, TaskUid
from calcify.state import State, load_state
from tests.state.helpers import CHORES, ERRANDS, WatchedStore, pending, task

FINISHED = [TaskStatus.COMPLETED, TaskStatus.CANCELLED]
UNHELD = [('garden', 'a'), (CHORES.id, 'unheld')]


@pytest.fixture
def store() -> WatchedStore:
    return WatchedStore()


def _rename(held: Task) -> Task:
    return replace(held, summary='Water the ferns')


async def _open_tasks(state: State) -> set[Task]:
    async with state.subscribe() as subscription:
        return set(subscription.open_tasks)


def test_it_is_a_writer_and_a_feed(store: WatchedStore):
    async def run():
        state = await load_state(store)
        writer: TaskWriter = state
        feed: TaskFeed = state
        assert writer is feed

    asyncio.run(run())


def test_create_returns_the_stored_task_and_publishes_it(store: WatchedStore):
    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            created = await state.create(task('a'))

            assert created.etag != ''
            assert await pending(subscription) == [TaskAdded(created)]
            assert await _open_tasks(state) == {created}

    asyncio.run(run())


def test_create_in_a_list_that_is_not_held_is_not_found(store: WatchedStore):
    async def run():
        state = await load_state(store)

        with pytest.raises(NotFound):
            _ = await state.create(task('a', 'garden'))
        assert store.writes == []

    asyncio.run(run())


def test_a_conflict_on_create_is_passed_on_without_a_sync(store: WatchedStore):
    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            _ = store.put(task('a'))

            with pytest.raises(Conflict):
                _ = await state.create(task('a'))
            assert await pending(subscription) == []
            assert store.calls == []

    asyncio.run(run())


def test_a_sync_after_a_create_publishes_nothing(store: WatchedStore):
    async def run():
        state = await load_state(store)
        _ = await state.create(task('a'))
        async with state.subscribe() as subscription:
            await state.sync()

            assert await pending(subscription) == []

    asyncio.run(run())


def test_a_created_task_that_another_client_removes_is_deleted_by_the_next_sync(store: WatchedStore):
    async def run():
        state = await load_state(store)
        created = await state.create(task('a'))
        async with state.subscribe() as subscription:
            store.remove(CHORES.id, created.uid)
            await state.sync()

            assert await pending(subscription) == [TaskDeleted(created)]
            assert await _open_tasks(state) == set()

    asyncio.run(run())


def test_change_returns_the_stored_task_and_publishes_it(store: WatchedStore):
    held = store.put(task('a'))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            changed = await state.change(CHORES.id, 'a', _rename, if_match=held.etag)

            assert changed.etag != held.etag
            assert changed == replace(_rename(held), etag=changed.etag)
            assert await pending(subscription) == [TaskUpdated(held, changed)]
            await state.sync()
            assert await pending(subscription) == []

    asyncio.run(run())


@pytest.mark.parametrize(('list_id', 'uid'), UNHELD)
def test_a_change_to_a_task_that_is_not_held_is_not_found(store: WatchedStore, list_id: ListId, uid: TaskUid):
    held = store.put(task('a'))
    seen: list[Task] = []

    def change(current: Task) -> Task:
        seen.append(current)
        return _rename(current)

    async def run():
        state = await load_state(store)

        for if_match in (held.etag, '"stale"', None):
            with pytest.raises(NotFound):
                _ = await state.change(list_id, uid, change, if_match=if_match)
        assert (seen, store.writes) == ([], [])

    asyncio.run(run())


def _another(_etag: ETag) -> ETag:
    return '"stale"'


def _unquoted(etag: ETag) -> ETag:
    return etag.strip('"')


def _weak(etag: ETag) -> ETag:
    return f'W/{etag}'


@pytest.mark.parametrize('stale', [_another, _unquoted, _weak])
def test_a_change_at_a_stale_etag_is_a_conflict(store: WatchedStore, stale: Callable[[ETag], ETag]):
    held = store.put(task('a'))

    def change(current: Task) -> Task:
        raise AssertionError(f'called with {current}')

    async def run():
        state = await load_state(store)

        with pytest.raises(Conflict):
            _ = await state.change(CHORES.id, 'a', change, if_match=stale(held.etag))
        assert store.writes == []

    asyncio.run(run())


@pytest.mark.parametrize('error', [WrongStatus('finished'), UnknownMember('nobody')])
def test_the_error_of_a_change_is_passed_on(store: WatchedStore, error: Exception):
    held = store.put(task('a'))

    def change(_current: Task) -> Task:
        raise error

    async def run():
        state = await load_state(store)

        for if_match in (held.etag, None):
            with pytest.raises(type(error)) as raised:
                _ = await state.change(CHORES.id, 'a', change, if_match=if_match)
            assert raised.value is error
        assert store.writes == []

    asyncio.run(run())


def _as_held(held: Task) -> Task:
    return held


def _only_the_etag(held: Task) -> Task:
    return replace(held, etag='"ignored"')


@pytest.mark.parametrize('change', [_as_held, _only_the_etag])
def test_a_change_that_changes_nothing_is_not_written(store: WatchedStore, change: Callable[[Task], Task]):
    held = store.put(task('a'))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            for if_match in (held.etag, None):
                assert await state.change(CHORES.id, 'a', change, if_match=if_match) == held
            assert store.writes == []
            assert await pending(subscription) == []

    asyncio.run(run())


def test_the_etag_a_change_gives_is_ignored(store: WatchedStore):
    held = store.put(task('a'))

    async def run():
        state = await load_state(store)

        changed = await state.change(
            CHORES.id, 'a', lambda current: replace(_rename(current), etag='"ignored"'), if_match=held.etag
        )

        assert changed.summary == 'Water the ferns'

    asyncio.run(run())


def _another_uid(held: Task) -> Task:
    return replace(held, uid='other')


def _another_list(held: Task) -> Task:
    return replace(held, list_id=ERRANDS.id)


@pytest.mark.parametrize('change', [_another_uid, _another_list])
def test_a_change_that_gives_another_task_is_refused(store: WatchedStore, change: Callable[[Task], Task]):
    held = store.put(task('a'))

    async def run():
        state = await load_state(store)

        with pytest.raises(ValueError):
            _ = await state.change(CHORES.id, 'a', change, if_match=held.etag)
        assert store.writes == []

    asyncio.run(run())


def test_a_refused_change_publishes_what_the_server_holds(store: WatchedStore):
    held = store.put(task('a'))
    seen: list[Task] = []

    def change(current: Task) -> Task:
        seen.append(current)
        return _rename(current)

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            theirs = store.put(replace(held, summary='Theirs'))

            with pytest.raises(Conflict):
                _ = await state.change(CHORES.id, 'a', change, if_match=held.etag)
            assert await pending(subscription) == [TaskUpdated(held, theirs)]
            assert store.writes == ['update']
            assert seen == [held]

    asyncio.run(run())


def test_a_refused_change_to_a_deleted_task_publishes_the_delete(store: WatchedStore):
    held = store.put(task('a'))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            store.remove(CHORES.id, 'a')

            with pytest.raises(Conflict):
                _ = await state.change(CHORES.id, 'a', _rename, if_match=held.etag)
            assert await pending(subscription) == [TaskDeleted(held)]

    asyncio.run(run())


def test_a_refused_change_to_a_created_task_that_is_gone_publishes_the_delete(store: WatchedStore):
    async def run():
        state = await load_state(store)
        created = await state.create(task('a'))
        async with state.subscribe() as subscription:
            store.remove(CHORES.id, 'a')

            with pytest.raises(Conflict):
                _ = await state.change(CHORES.id, 'a', _rename, if_match=created.etag)
            assert await pending(subscription) == [TaskDeleted(created)]
            with pytest.raises(NotFound):
                _ = await state.change(CHORES.id, 'a', _rename, if_match=created.etag)

    asyncio.run(run())


def test_a_refusal_is_a_conflict_when_the_sync_after_it_fails(store: WatchedStore, caplog: pytest.LogCaptureFixture):
    held = store.put(task('a'))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            _ = store.put(replace(held, summary='Theirs'))
            store.failures[CHORES.id] = StoreError('no answer')

            with pytest.raises(Conflict):
                _ = await state.change(CHORES.id, 'a', _rename, if_match=held.etag)
            assert await pending(subscription) == []
            assert await _open_tasks(state) == {held}
            assert [record.levelno for record in caplog.records] == [logging.WARNING]

    asyncio.run(run())


def test_a_finished_task_can_be_reopened(store: WatchedStore):
    held = store.put(task('a', status=TaskStatus.COMPLETED))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            reopened = await state.change(
                CHORES.id, 'a', lambda done: replace(done, status=TaskStatus.NEEDS_ACTION), if_match=held.etag
            )

            assert reopened.is_open
            assert await pending(subscription) == [TaskUpdated(held, reopened)]

    asyncio.run(run())


def _complete(held: Task) -> Task:
    return replace(held, status=TaskStatus.COMPLETED)


def _recording(change: Callable[[Task], Task], seen: list[Task]) -> Callable[[Task], Task]:
    """``change``, which records each task it is given in ``seen``."""

    def recorded(current: Task) -> Task:
        seen.append(current)
        return change(current)

    return recorded


def test_a_change_without_if_match_is_written_at_once_when_accepted(store: WatchedStore):
    held = store.put(task('a'))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            changed = await state.change(CHORES.id, 'a', _rename, if_match=None)

            assert changed == replace(_rename(held), etag=changed.etag)
            assert changed.etag != held.etag
            assert store.writes == ['update']
            assert await pending(subscription) == [TaskUpdated(held, changed)]
            await state.sync()
            assert await pending(subscription) == []

    asyncio.run(run())


def test_a_change_without_if_match_is_reapplied_after_a_refusal(store: WatchedStore):
    held = store.put(task('a'))
    seen: list[Task] = []

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            theirs = store.put(replace(held, summary='Theirs'))

            mine = await state.change(CHORES.id, 'a', _recording(_complete, seen), if_match=None)

            assert seen == [held, theirs]
            assert mine == replace(_complete(theirs), etag=mine.etag)
            assert await pending(subscription) == [TaskUpdated(held, theirs), TaskUpdated(theirs, mine)]

    asyncio.run(run())


def test_a_change_without_if_match_is_accepted_on_the_third_attempt(store: WatchedStore):
    held = store.put(task('a'))
    renamed = replace(held, summary='Theirs')
    store.meanwhile = [
        lambda: store.put(renamed),
        lambda: store.put(replace(renamed, description='Also theirs')),
    ]

    async def run():
        state = await load_state(store)

        mine = await state.change(CHORES.id, 'a', _complete, if_match=None)

        assert store.writes == ['update'] * 3
        assert (mine.summary, mine.description, mine.status) == ('Theirs', 'Also theirs', TaskStatus.COMPLETED)
        assert (await store.load(CHORES.id)).tasks == (mine,)

    asyncio.run(run())


def test_a_change_without_if_match_refused_three_times_is_a_conflict(store: WatchedStore):
    held = store.put(task('a'))
    theirs: list[Task] = []
    store.meanwhile = [
        lambda summary=summary: theirs.append(store.put(replace(held, summary=summary)))
        for summary in ('First', 'Second', 'Third')
    ]

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            with pytest.raises(Conflict):
                _ = await state.change(CHORES.id, 'a', _complete, if_match=None)

            assert store.writes == ['update'] * 3
            assert [list_id for list_id, _ in store.calls] == [CHORES.id] * 3
            assert await pending(subscription) == [
                TaskUpdated(before, after) for before, after in pairwise([held, *theirs])
            ]

    asyncio.run(run())


def test_a_change_without_if_match_to_a_task_another_client_deleted_is_not_found(store: WatchedStore):
    held = store.put(task('a'))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            store.remove(CHORES.id, 'a')

            with pytest.raises(NotFound):
                _ = await state.change(CHORES.id, 'a', _rename, if_match=None)
            assert await pending(subscription) == [TaskDeleted(held)]
            assert store.writes == ['update']

    asyncio.run(run())


def test_a_change_without_if_match_to_a_created_task_that_is_gone_is_not_found(store: WatchedStore):
    async def run():
        state = await load_state(store)
        created = await state.create(task('a'))
        async with state.subscribe() as subscription:
            store.remove(CHORES.id, 'a')

            with pytest.raises(NotFound):
                _ = await state.change(CHORES.id, 'a', _rename, if_match=None)
            assert await pending(subscription) == [TaskDeleted(created)]
            assert store.writes == ['create', 'update']

    asyncio.run(run())


def test_a_task_gone_after_the_third_refusal_is_not_found(store: WatchedStore):
    held = store.put(task('a'))
    store.meanwhile = [
        lambda: store.put(replace(held, summary='First')),
        lambda: store.put(replace(held, summary='Second')),
        lambda: store.remove(CHORES.id, 'a'),
    ]

    async def run():
        state = await load_state(store)

        with pytest.raises(NotFound):
            _ = await state.change(CHORES.id, 'a', _complete, if_match=None)

    asyncio.run(run())


def _on_the_second_attempt(second: Callable[[Task], Task]) -> Callable[[Task], Task]:
    """A change that renames the task, until it is given another client's ``Theirs``: then it is ``second``."""
    return lambda current: second(current) if current.summary == 'Theirs' else _rename(current)


def test_the_error_of_a_reapplied_change_is_passed_on(store: WatchedStore):
    held = store.put(task('a'))
    error = WrongStatus('finished')

    def refuse(_current: Task) -> Task:
        raise error

    async def run():
        state = await load_state(store)
        _ = store.put(replace(held, summary='Theirs'))

        with pytest.raises(WrongStatus) as raised:
            _ = await state.change(CHORES.id, 'a', _on_the_second_attempt(refuse), if_match=None)
        assert raised.value is error
        assert store.writes == ['update']

    asyncio.run(run())


def test_a_reapplied_change_that_changes_nothing_is_not_written(store: WatchedStore):
    held = store.put(task('a'))

    async def run():
        state = await load_state(store)
        theirs = store.put(replace(held, summary='Theirs'))

        assert await state.change(CHORES.id, 'a', _on_the_second_attempt(_as_held), if_match=None) == theirs
        assert store.writes == ['update']

    asyncio.run(run())


@pytest.mark.parametrize('change', [_another_uid, _another_list])
def test_a_reapplied_change_that_gives_another_task_is_refused(store: WatchedStore, change: Callable[[Task], Task]):
    held = store.put(task('a'))

    async def run():
        state = await load_state(store)
        _ = store.put(replace(held, summary='Theirs'))

        with pytest.raises(ValueError):
            _ = await state.change(CHORES.id, 'a', _on_the_second_attempt(change), if_match=None)
        assert store.writes == ['update']

    asyncio.run(run())


def test_a_change_without_if_match_fails_when_the_sync_after_a_refusal_does(store: WatchedStore):
    held = store.put(task('a'))
    error = StoreError('no answer')

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            _ = store.put(replace(held, summary='Theirs'))
            store.failures[CHORES.id] = error

            with pytest.raises(StoreError) as raised:
                _ = await state.change(CHORES.id, 'a', _rename, if_match=None)
            assert raised.value is error
            assert store.writes == ['update']
            assert await pending(subscription) == []
            assert await _open_tasks(state) == {held}

    asyncio.run(run())


def test_delete_drops_the_task_and_publishes_it(store: WatchedStore):
    held = store.put(task('a'))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            await state.delete(CHORES.id, 'a', if_match=held.etag)

            assert await pending(subscription) == [TaskDeleted(held)]
            assert await _open_tasks(state) == set()
            await state.sync()
            assert await pending(subscription) == []

    asyncio.run(run())


@pytest.mark.parametrize(('list_id', 'uid'), UNHELD)
def test_a_delete_of_a_task_that_is_not_held_is_not_found(store: WatchedStore, list_id: ListId, uid: TaskUid):
    held = store.put(task('a'))

    async def run():
        state = await load_state(store)

        for if_match in (held.etag, '"stale"'):
            with pytest.raises(NotFound):
                await state.delete(list_id, uid, if_match=if_match)
        assert store.writes == []

    asyncio.run(run())


@pytest.mark.parametrize('status', [TaskStatus.NEEDS_ACTION, *FINISHED])
def test_a_delete_at_a_stale_etag_is_a_conflict(store: WatchedStore, status: TaskStatus):
    _ = store.put(task('a', status=status))

    async def run():
        state = await load_state(store)

        with pytest.raises(Conflict):
            await state.delete(CHORES.id, 'a', if_match='"stale"')
        assert store.writes == []

    asyncio.run(run())


@pytest.mark.parametrize('status', FINISHED)
def test_a_finished_task_is_not_deleted(store: WatchedStore, status: TaskStatus):
    held = store.put(task('a', status=status))

    async def run():
        state = await load_state(store)

        with pytest.raises(WrongStatus):
            await state.delete(CHORES.id, 'a', if_match=held.etag)
        assert store.writes == []

    asyncio.run(run())


def test_a_refused_delete_is_not_reapplied(store: WatchedStore):
    held = store.put(task('a'))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            theirs = store.put(replace(held, summary='Theirs'))

            with pytest.raises(Conflict):
                await state.delete(CHORES.id, 'a', if_match=held.etag)
            assert await pending(subscription) == [TaskUpdated(held, theirs)]
            assert store.writes == ['delete']

    asyncio.run(run())


def test_a_delete_of_a_task_another_client_deleted_is_a_conflict(store: WatchedStore):
    held = store.put(task('a'))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            store.remove(CHORES.id, 'a')

            with pytest.raises(Conflict):
                await state.delete(CHORES.id, 'a', if_match=held.etag)
            assert await pending(subscription) == [TaskDeleted(held)]

    asyncio.run(run())


def test_a_delete_of_a_created_task_that_is_gone_is_a_conflict(store: WatchedStore):
    async def run():
        state = await load_state(store)
        created = await state.create(task('a'))
        async with state.subscribe() as subscription:
            store.remove(CHORES.id, 'a')

            with pytest.raises(Conflict):
                await state.delete(CHORES.id, 'a', if_match=created.etag)
            assert await pending(subscription) == [TaskDeleted(created)]

    asyncio.run(run())


type _Write = Callable[[State, Task], Coroutine[object, object, object]]
"""One of the three writes, given the held task."""


def _create(state: State, _held: Task) -> Coroutine[object, object, object]:
    return state.create(task('new'))


def _change(state: State, held: Task) -> Coroutine[object, object, object]:
    return state.change(held.list_id, held.uid, _rename, if_match=held.etag)


def _delete(state: State, held: Task) -> Coroutine[object, object, object]:
    return state.delete(held.list_id, held.uid, if_match=held.etag)


def _change_without_if_match(state: State, held: Task) -> Coroutine[object, object, object]:
    return state.change(held.list_id, held.uid, _rename, if_match=None)


@pytest.mark.parametrize(
    ('write', 'error'),
    [
        (_create, StoreError('no answer')),
        (_change, StoreError('no answer')),
        (_change_without_if_match, StoreError('no answer')),
        (_delete, StoreError('no answer')),
        (_create, UnwritableTask('no such date')),
        (_change, UnwritableTask('no such date')),
        (_change_without_if_match, UnwritableTask('no such date')),
    ],
)
def test_a_write_that_fails_changes_nothing(store: WatchedStore, write: _Write, error: Exception):
    held = store.put(task('a'))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            store.write_failure = error

            with pytest.raises(type(error)) as raised:
                _ = await write(state, held)
            assert raised.value is error
            assert len(store.writes) == 1
            assert await pending(subscription) == []
            assert await _open_tasks(state) == {held}
            assert store.calls == []

    asyncio.run(run())


def test_a_write_waits_for_the_sync_of_its_list(store: WatchedStore):
    held = store.put(task('a'))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            theirs = store.put(replace(held, summary='Theirs'))
            store.hold()
            syncing = asyncio.create_task(state.sync())
            _ = await store.waiting.wait()
            # At the ETag only the sync brings.
            writing = asyncio.create_task(
                state.change(CHORES.id, 'a', lambda current: replace(current, priority=1), if_match=theirs.etag)
            )
            await asyncio.sleep(0.01)
            assert store.writes == []

            store.release()
            mine = await writing
            await syncing
            assert await pending(subscription) == [TaskUpdated(held, theirs), TaskUpdated(theirs, mine)]

    asyncio.run(run())


def test_a_sync_waits_for_a_write_to_the_list(store: WatchedStore):
    held = store.put(task('a'))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            store.hold_writes()
            writing = asyncio.create_task(state.change(CHORES.id, 'a', _rename, if_match=held.etag))
            _ = await store.writing.wait()
            syncing = asyncio.create_task(state.sync())
            await asyncio.sleep(0.01)
            assert store.calls == []

            store.release_writes()
            mine = await writing
            await syncing
            assert [list_id for list_id, _ in store.calls] == [CHORES.id, ERRANDS.id]
            assert await pending(subscription) == [TaskUpdated(held, mine)]

    asyncio.run(run())


def test_a_write_does_not_wait_for_the_sync_of_another_list(store: WatchedStore):
    async def run():
        state = await load_state(store)
        store.hold()
        syncing = asyncio.create_task(state.sync())
        _ = await store.waiting.wait()

        async with asyncio.timeout(1):
            _ = await state.create(task('a', ERRANDS.id))
        assert not syncing.done()

        store.release()
        await syncing

    asyncio.run(run())


def test_the_lock_of_a_list_is_held_from_a_refusal_to_the_next_attempt(store: WatchedStore):
    held = store.put(task('a'))

    async def run():
        state = await load_state(store)
        _ = store.put(replace(held, summary='Theirs'))
        store.hold()
        reapplying = asyncio.create_task(state.change(CHORES.id, 'a', _complete, if_match=None))
        _ = await store.waiting.wait()

        creating = asyncio.create_task(state.create(task('b')))
        async with asyncio.timeout(1):
            _ = await state.create(task('c', ERRANDS.id))
        await asyncio.sleep(0.01)
        assert store.writes == ['update', 'create']
        assert not creating.done()

        store.release()
        _ = await reapplying
        _ = await creating
        assert store.writes == ['update', 'create', 'update', 'create']

    asyncio.run(run())


def test_two_writes_at_one_etag_give_one_success_and_one_conflict(store: WatchedStore):
    held = store.put(task('a'))

    async def run():
        state = await load_state(store)
        store.hold_writes()
        first = asyncio.create_task(state.change(CHORES.id, 'a', _rename, if_match=held.etag))
        second = asyncio.create_task(
            state.change(CHORES.id, 'a', lambda current: replace(current, priority=1), if_match=held.etag)
        )
        _ = await store.writing.wait()
        await asyncio.sleep(0.01)
        store.release_writes()

        assert (await first).summary == 'Water the ferns'
        with pytest.raises(Conflict):
            _ = await second
        assert store.writes == ['update']

    asyncio.run(run())
