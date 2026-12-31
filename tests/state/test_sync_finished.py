"""The ``SyncFinished`` that ends a sync pass, and what ``State`` keeps of the passes."""

import asyncio
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from calcify.model.changes import (
    ListAdded,
    ListRemoved,
    ListUpdated,
    SyncCause,
    SyncFinished,
    TaskAdded,
    TaskDeleted,
    TaskUpdated,
)
from calcify.model.ports import Conflict, StoreError
from calcify.model.tasks import TaskList, TaskStatus
from calcify.state import load_state
from tests.state.helpers import CHORES, ERRANDS, WatchedStore, everything, task

GARDEN = TaskList('garden', 'Garden')
START = datetime(2027, 1, 6, 8, tzinfo=UTC)
CAUSE = SyncCause.REFUSED_WRITE
"""The cause of a ``sync`` that names none."""


@pytest.fixture
def store() -> WatchedStore:
    return WatchedStore()


def _at_start() -> datetime:
    return START


def test_it_follows_every_change_of_the_pass(store: WatchedStore):
    chore = store.put(task('chore'))
    milk = store.put(task('milk', ERRANDS.id))
    shopping = replace(ERRANDS, name='Shopping')

    async def run():
        state = await load_state(store, now=_at_start)
        async with state.subscribe() as subscription:
            store.remove_list(CHORES.id)
            store.rename_list(ERRANDS.id, shopping.name)
            store.add_list(GARDEN)
            weed = store.put(task('weed', GARDEN.id))
            oat_milk = store.put(replace(milk, summary='Buy oat milk'))
            await state.sync()

            assert await everything(subscription) == [
                TaskDeleted(chore),
                ListRemoved(CHORES),
                ListUpdated(ERRANDS, shopping),
                ListAdded(GARDEN),
                TaskAdded(weed),
                TaskUpdated(milk, oat_milk),
                SyncFinished(START, complete=True, cause=CAUSE),
            ]

    asyncio.run(run())


@pytest.mark.parametrize('lists', [(), (CHORES, ERRANDS)], ids=['no lists', 'two lists'])
def test_a_pass_that_changes_nothing_publishes_only_it(lists: tuple[TaskList, ...]):
    async def run():
        state = await load_state(WatchedStore(lists), now=_at_start)
        async with state.subscribe() as subscription:
            await state.sync()

            assert await everything(subscription) == [SyncFinished(START, complete=True, cause=CAUSE)]

    asyncio.run(run())


def test_it_began_before_the_lookup(store: WatchedStore):
    now = START

    async def run():
        nonlocal now
        state = await load_state(store, now=lambda: now)
        async with state.subscribe() as subscription:
            store.hold_lookup()
            syncing = asyncio.create_task(state.sync())
            _ = await store.looking.wait()
            now = START + timedelta(minutes=1)
            store.release_lookup()
            await syncing

            assert await everything(subscription) == [SyncFinished(START, complete=True, cause=CAUSE)]

    asyncio.run(run())


def test_a_pass_that_waited_began_after_the_first_one_ended(store: WatchedStore):
    def syncs_so_far() -> datetime:
        return START + timedelta(seconds=len(store.calls))

    async def run():
        state = await load_state(store, now=syncs_so_far)
        async with state.subscribe() as subscription:
            store.hold()
            first = asyncio.create_task(state.sync())
            _ = await store.waiting.wait()
            second = asyncio.create_task(state.sync())
            # One turn of the loop, in which the second pass gets as far as waiting for the first.
            await asyncio.sleep(0)
            store.release()
            await first
            await second

            # The first pass made two `sync` calls, one for each list.
            assert await everything(subscription) == [
                SyncFinished(START, complete=True, cause=CAUSE),
                SyncFinished(START + timedelta(seconds=2), complete=True, cause=CAUSE),
            ]

    asyncio.run(run())


def _fail_the_lookup(store: WatchedStore):
    store.lookup_failure = StoreError('no answer')


def _fail_a_new_list(store: WatchedStore):
    store.add_list(GARDEN)
    store.failures[GARDEN.id] = StoreError('no answer')


def _fail_a_held_list(store: WatchedStore):
    store.failures[CHORES.id] = StoreError('no answer')


@pytest.mark.parametrize('fail', [_fail_the_lookup, _fail_a_new_list, _fail_a_held_list])
def test_a_pass_that_misses_something_is_not_complete(store: WatchedStore, fail: Callable[[WatchedStore], None]):
    async def run():
        state = await load_state(store, now=_at_start)
        async with state.subscribe() as subscription:
            milk = store.put(task('milk', ERRANDS.id))
            fail(store)
            await state.sync()

            assert await everything(subscription) == [TaskAdded(milk), SyncFinished(START, complete=False, cause=CAUSE)]
            assert not state.last_pass_complete

            store.lookup_failure = None
            store.failures.clear()
            await state.sync()

            assert (await everything(subscription))[-1] == SyncFinished(START, complete=True, cause=CAUSE)
            assert state.last_pass_complete

    asyncio.run(run())


@pytest.mark.parametrize('cause', SyncCause)
def test_the_last_pass_and_its_cause_are_kept_and_published(store: WatchedStore, cause: SyncCause):
    async def run():
        state = await load_state(store, now=_at_start)
        assert (state.passes, state.last_pass) == (0, None)
        async with state.subscribe() as subscription:
            await state.sync(cause)

            finished = SyncFinished(START, complete=True, cause=cause)
            assert await everything(subscription) == [finished]
            assert (state.passes, state.last_pass) == (1, finished)

    asyncio.run(run())


def test_a_pass_that_raises_is_counted_and_a_cancelled_one_is_not(store: WatchedStore):
    async def run():
        state = await load_state(store, now=_at_start)
        store.lookup_failure = RuntimeError('a bug')
        with pytest.raises(RuntimeError, match='a bug'):
            await state.sync(SyncCause.POLL)
        failed = SyncFinished(START, complete=False, cause=SyncCause.POLL)
        assert (state.passes, state.last_pass) == (1, failed)

        store.lookup_failure = None
        store.hold()
        syncing = asyncio.create_task(state.sync())
        _ = await store.waiting.wait()
        _ = syncing.cancel()
        with pytest.raises(asyncio.CancelledError):
            await syncing
        assert (state.passes, state.last_pass) == (1, failed)

    asyncio.run(run())


def test_a_lookup_that_raises_publishes_none(store: WatchedStore):
    async def run():
        state = await load_state(store, now=_at_start)
        async with state.subscribe() as subscription:
            store.lookup_failure = RuntimeError('a bug')
            with pytest.raises(RuntimeError, match='a bug'):
                await state.sync()
            assert await everything(subscription) == []
            assert not state.last_pass_complete

            store.lookup_failure = None
            await state.sync()
            assert await everything(subscription) == [SyncFinished(START, complete=True, cause=CAUSE)]
            assert state.last_pass_complete

    asyncio.run(run())


@pytest.mark.parametrize('before', [True, False], ids=['after the load', 'after an incomplete one'])
def test_whether_the_last_pass_was_complete_does_not_change_during_one(store: WatchedStore, before: bool):
    async def run():
        state = await load_state(store)
        assert state.last_pass_complete
        if not before:
            _fail_the_lookup(store)
            await state.sync()
            store.lookup_failure = None
        else:
            _fail_a_held_list(store)

        store.hold_lookup()
        syncing = asyncio.create_task(state.sync())
        _ = await store.looking.wait()
        assert state.last_pass_complete == before

        store.release_lookup()
        await syncing
        assert state.last_pass_complete != before

    asyncio.run(run())


@pytest.mark.parametrize('complete', [True, False], ids=['after a complete pass', 'after an incomplete one'])
def test_writes_do_not_change_whether_the_last_pass_was_complete(store: WatchedStore, complete: bool):
    async def run():
        state = await load_state(store)
        if not complete:
            _fail_the_lookup(store)
            await state.sync()

        created = await state.create(task('a'))
        _ = store.put(replace(created, summary='Theirs'))
        # Refused, so the list is synced.
        with pytest.raises(Conflict):
            await state.delete(CHORES.id, 'a', if_match=created.etag)
        changed = await state.change(CHORES.id, 'a', lambda held: replace(held, priority=1), if_match=None)
        await state.delete(CHORES.id, 'a', if_match=changed.etag)

        assert state.last_pass_complete == complete

    asyncio.run(run())


def test_a_cancelled_pass_publishes_none(store: WatchedStore):
    async def run():
        state = await load_state(store, now=_at_start)
        async with state.subscribe() as subscription:
            store.hold()
            syncing = asyncio.create_task(state.sync())
            _ = await store.waiting.wait()
            _ = syncing.cancel()
            with pytest.raises(asyncio.CancelledError):
                await syncing
            assert await everything(subscription) == []

            store.release()
            await state.sync()
            assert await everything(subscription) == [SyncFinished(START, complete=True, cause=CAUSE)]

    asyncio.run(run())


def test_a_completion_being_written_is_published_before_it(store: WatchedStore):
    held = store.put(task('a'))

    async def run():
        state = await load_state(store, now=_at_start)
        async with state.subscribe() as subscription:
            store.hold_writes()
            writing = asyncio.create_task(
                state.change(
                    CHORES.id, 'a', lambda open_: replace(open_, status=TaskStatus.COMPLETED), if_match=held.etag
                )
            )
            _ = await store.writing.wait()
            syncing = asyncio.create_task(state.sync())
            # One turn of the loop, in which the pass gets as far as waiting for the write.
            await asyncio.sleep(0)
            store.release_writes()
            completed = await writing
            await syncing

            assert await everything(subscription) == [
                TaskUpdated(held, completed),
                SyncFinished(START, complete=True, cause=CAUSE),
            ]

    asyncio.run(run())


def test_a_write_publishes_none(store: WatchedStore):
    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            created = await state.create(task('a'))
            changed = await state.change(
                CHORES.id, 'a', lambda held: replace(held, summary='Water'), if_match=created.etag
            )
            await state.delete(CHORES.id, 'a', if_match=changed.etag)

            assert await everything(subscription) == [
                TaskAdded(created),
                TaskUpdated(created, changed),
                TaskDeleted(changed),
            ]

    asyncio.run(run())


@pytest.mark.parametrize('checked', [True, False], ids=['with if_match', 'without if_match'])
def test_a_refused_write_that_syncs_its_list_publishes_none(store: WatchedStore, checked: bool):
    held = store.put(task('a'))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            theirs = store.put(replace(held, summary='Theirs'))
            if checked:
                with pytest.raises(Conflict):
                    await state.delete(CHORES.id, 'a', if_match=held.etag)
                expected = [TaskUpdated(held, theirs)]
            else:
                mine = await state.change(CHORES.id, 'a', lambda current: replace(current, priority=1), if_match=None)
                expected = [TaskUpdated(held, theirs), TaskUpdated(theirs, mine)]

            assert store.calls != []
            assert await everything(subscription) == expected

    asyncio.run(run())
