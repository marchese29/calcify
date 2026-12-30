"""Syncing the local copy, and the changes it publishes."""

import asyncio
import logging
from dataclasses import replace

import pytest

from calcify.model.changes import TaskAdded, TaskDeleted, TaskUpdated
from calcify.model.ports import DeltaSync, FullSync, StoreError, SyncToken
from calcify.model.tasks import ListId, TaskStatus
from calcify.state import load_state
from tests.state.helpers import CHORES, ERRANDS, WatchedStore, pending, task
from tests.support.task_store import InMemoryTaskStore


@pytest.fixture
def store() -> WatchedStore:
    return WatchedStore()


def test_an_add_an_edit_and_a_delete_are_published_deletion_first(store: WatchedStore):
    before = store.put(task('edited'))
    deleted = store.put(task('deleted'))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            added = store.put(task('added'))
            after = store.put(replace(before, summary='Water the ferns'))
            store.remove(CHORES.id, deleted.uid)
            await state.sync()

            first, *rest = await pending(subscription)
            assert first == TaskDeleted(deleted)
            assert len(rest) == 2
            assert set(rest) == {TaskAdded(added), TaskUpdated(before, after)}

    asyncio.run(run())


def test_changes_to_tasks_that_are_not_open_are_published(store: WatchedStore):
    done = store.put(task('done', status=TaskStatus.COMPLETED))
    skipped = store.put(task('skipped', status=TaskStatus.CANCELLED))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            reopened = store.put(replace(done, status=TaskStatus.NEEDS_ACTION))
            await state.sync()
            assert await pending(subscription) == [TaskUpdated(done, reopened)]

            store.remove(CHORES.id, skipped.uid)
            await state.sync()
            assert await pending(subscription) == [TaskDeleted(skipped)]

    asyncio.run(run())


def test_only_a_difference_is_published(store: WatchedStore):
    stored = store.put(task('a'))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            await state.sync()
            assert await pending(subscription) == []

            touched = store.put(stored)
            await state.sync()
            assert await pending(subscription) == [TaskUpdated(stored, touched)]

    asyncio.run(run())


class _RepeatingStore(InMemoryTaskStore):
    """Its ``DeltaSync`` names every task, changed or not."""

    async def sync(self, list_id: ListId, token: SyncToken) -> FullSync | DeltaSync:
        full = await self.load(list_id)
        return DeltaSync(full.tasks, (), full.token)


def test_a_delta_naming_an_equal_task_publishes_nothing():
    store = _RepeatingStore([CHORES])
    _ = store.put(task('a'))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            await state.sync()
            assert await pending(subscription) == []

    asyncio.run(run())


def test_a_full_reload_publishes_only_the_real_differences(store: WatchedStore):
    _ = store.put(task('untouched'))
    before = store.put(task('edited'))
    deleted = store.put(task('deleted'))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            added = store.put(task('added'))
            after = store.put(replace(before, summary='Water the ferns'))
            store.remove(CHORES.id, deleted.uid)
            store.refuse_tokens()
            await state.sync()

            changes = await pending(subscription)
            assert len(changes) == 3
            assert set(changes) == {TaskDeleted(deleted), TaskAdded(added), TaskUpdated(before, after)}

    asyncio.run(run())


def test_one_uid_in_two_lists_is_two_tasks(store: WatchedStore):
    chore = store.put(task('same'))
    errand = store.put(task('same', ERRANDS.id))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            store.remove(CHORES.id, chore.uid)
            await state.sync()
            assert await pending(subscription) == [TaskDeleted(chore)]

        async with state.subscribe() as subscription:
            assert subscription.open_tasks == (errand,)

    asyncio.run(run())


def test_every_sync_passes_the_latest_token_of_each_list(store: WatchedStore):
    async def run():
        state = await load_state(store)
        for round_number in range(3):
            _ = store.put(task(f'chore {round_number}'))
            latest = dict(store.latest)
            store.calls.clear()
            await state.sync()

            assert store.calls == [(CHORES.id, latest[CHORES.id]), (ERRANDS.id, latest[ERRANDS.id])]
            assert store.latest[CHORES.id] != latest[CHORES.id]

    asyncio.run(run())


def test_an_outage_keeps_the_tasks_and_logs_each_list(store: WatchedStore, caplog: pytest.LogCaptureFixture):
    held = store.put(task('held'))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            added = store.put(task('added', ERRANDS.id))
            store.reachable = False
            await state.sync()

            assert await pending(subscription) == []
            warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
            assert len(warnings) == 3
            assert 'look up' in warnings[0].getMessage()
            assert CHORES.id in warnings[1].getMessage()
            assert ERRANDS.id in warnings[2].getMessage()
            async with state.subscribe() as during:
                assert during.open_tasks == (held,)

            store.reachable = True
            await state.sync()
            assert await pending(subscription) == [TaskAdded(added)]

    asyncio.run(run())


def test_a_list_that_fails_does_not_stop_the_others(store: WatchedStore):
    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            added = store.put(task('added', ERRANDS.id))
            store.failures[CHORES.id] = StoreError('no answer')
            await state.sync()
            assert await pending(subscription) == [TaskAdded(added)]

    asyncio.run(run())


def test_any_other_error_is_raised(store: WatchedStore):
    async def run():
        state = await load_state(store)
        store.failures[CHORES.id] = RuntimeError('a bug')
        with pytest.raises(RuntimeError, match='a bug'):
            await state.sync()

    asyncio.run(run())


def test_a_second_sync_waits_for_the_first(store: WatchedStore):
    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            early = store.put(task('early'))
            store.hold()
            first = asyncio.create_task(state.sync())
            _ = await store.waiting.wait()
            late = store.put(task('late'))
            second = asyncio.create_task(state.sync())
            await asyncio.sleep(0.01)
            assert [list_id for list_id, _ in store.calls] == [CHORES.id]

            store.release()
            await first
            await second
            assert [list_id for list_id, _ in store.calls] == [CHORES.id, ERRANDS.id, CHORES.id, ERRANDS.id]
            assert await pending(subscription) == [TaskAdded(early), TaskAdded(late)]

    asyncio.run(run())


def test_subscribing_does_not_wait_for_a_sync(store: WatchedStore):
    async def run():
        state = await load_state(store)
        added = store.put(task('added'))
        store.hold()
        syncing = asyncio.create_task(state.sync())
        _ = await store.waiting.wait()

        async with asyncio.timeout(1), state.subscribe() as during:
            assert during.open_tasks == ()
            store.release()
            await syncing
            assert await pending(during) == [TaskAdded(added)]

        async with state.subscribe() as after:
            assert after.open_tasks == (added,)
            assert await pending(after) == []

    asyncio.run(run())


def test_a_cancelled_sync_changes_nothing(store: WatchedStore):
    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            added = store.put(task('added'))
            store.hold()
            syncing = asyncio.create_task(state.sync())
            _ = await store.waiting.wait()
            _ = syncing.cancel()
            with pytest.raises(asyncio.CancelledError):
                await syncing

            assert await pending(subscription) == []
            async with state.subscribe() as during:
                assert during.open_tasks == ()

            store.release()
            await state.sync()
            assert await pending(subscription) == [TaskAdded(added)]

    asyncio.run(run())
