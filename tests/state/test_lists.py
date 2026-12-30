"""Task lists that appear, are renamed or go away while the local copy is running."""

import asyncio
import logging
from collections.abc import AsyncIterator
from dataclasses import replace

import pytest

from calcify.model.changes import Change, ListAdded, ListUpdated, TaskAdded, TaskUpdated
from calcify.model.ports import NotFound, StoreError, TaskFeed, TaskWriter
from calcify.model.tasks import TaskList, TaskStatus
from calcify.state import load_state
from calcify.state.subscriber import Changes
from tests.state.helpers import CHORES, ERRANDS, WatchedStore, pending, task

GARDEN = TaskList('garden', 'Garden')
PANTRY = TaskList('pantry', 'Pantry')
HOUSE = TaskList(CHORES.id, 'House')


@pytest.fixture
def store() -> WatchedStore:
    return WatchedStore()


def _warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Every warning in the test, from any logger: on the fake the count is not filtered (epic plan, choice 17)."""
    return [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING]


def test_a_new_list_is_published_before_its_tasks(store: WatchedStore):
    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            store.add_list(GARDEN)
            weed = store.put(task('weed', GARDEN.id))
            mow = store.put(task('mow', GARDEN.id, TaskStatus.COMPLETED))
            await state.sync()

            assert await pending(subscription) == [ListAdded(GARDEN), TaskAdded(weed), TaskAdded(mow)]

        async with state.subscribe() as after:
            assert after.lists == (CHORES, ERRANDS, GARDEN)
            assert after.open_tasks == (weed,)

    asyncio.run(run())


def test_a_new_list_can_be_written_to_once_it_is_published(store: WatchedStore):
    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            store.add_list(GARDEN)
            with pytest.raises(NotFound):
                _ = await state.create(task('weed', GARDEN.id))
            assert store.writes == []

            await state.sync()
            assert await pending(subscription) == [ListAdded(GARDEN)]

            stored = await state.create(task('weed', GARDEN.id))
            assert await pending(subscription) == [TaskAdded(stored)]

    asyncio.run(run())


def test_an_empty_new_list_is_published_alone(store: WatchedStore):
    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            store.add_list(GARDEN)
            await state.sync()

            assert await pending(subscription) == [ListAdded(GARDEN)]

    asyncio.run(run())


def test_a_new_list_is_loaded_once_and_synced_from_the_next_pass(store: WatchedStore):
    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            store.add_list(GARDEN)
            _ = store.put(task('weed', GARDEN.id))
            store.loads.clear()
            await state.sync()

            assert store.loads == [GARDEN.id]
            assert [list_id for list_id, _ in store.calls] == [CHORES.id, ERRANDS.id]
            _ = await pending(subscription)

            token = store.latest[GARDEN.id]
            store.calls.clear()
            await state.sync()

            assert [call for call in store.calls if call[0] == GARDEN.id] == [(GARDEN.id, token)]
            assert store.loads == [GARDEN.id]
            assert await pending(subscription) == []

    asyncio.run(run())


def test_a_renamed_list_is_published_once(store: WatchedStore):
    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            store.rename_list(CHORES.id, HOUSE.name)
            await state.sync()
            assert await pending(subscription) == [ListUpdated(CHORES, HOUSE)]

            async with state.subscribe() as after:
                assert after.lists == (HOUSE, ERRANDS)

            await state.sync()
            assert await pending(subscription) == []

    asyncio.run(run())


def test_a_sync_without_a_list_change_looks_the_lists_up_once_and_publishes_none(store: WatchedStore):
    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            store.lookups = 0
            await state.sync()

            assert store.lookups == 1
            assert await pending(subscription) == []

    asyncio.run(run())


def test_renames_are_published_before_new_lists_and_both_before_task_changes(store: WatchedStore):
    before = store.put(task('milk', ERRANDS.id))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            store.rename_list(CHORES.id, HOUSE.name)
            store.add_list(GARDEN)
            after = store.put(replace(before, summary='Buy oat milk'))
            await state.sync()

            assert await pending(subscription) == [
                ListUpdated(CHORES, HOUSE),
                ListAdded(GARDEN),
                TaskUpdated(before, after),
            ]

    asyncio.run(run())


def test_a_failed_lookup_keeps_the_lists_and_still_syncs_them(store: WatchedStore, caplog: pytest.LogCaptureFixture):
    before = store.put(task('milk', ERRANDS.id))

    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            store.add_list(GARDEN)
            after = store.put(replace(before, summary='Buy oat milk'))
            store.lookup_failure = StoreError('no answer')
            await state.sync()

            assert await pending(subscription) == [TaskUpdated(before, after)]
            async with state.subscribe() as during:
                assert during.lists == (CHORES, ERRANDS)
            [warning] = _warnings(caplog)
            assert 'look up the task lists' in warning

            caplog.clear()
            store.lookup_failure = None
            await state.sync()

            assert await pending(subscription) == [ListAdded(GARDEN)]
            assert _warnings(caplog) == []

    asyncio.run(run())


def test_a_new_list_that_cannot_be_loaded_is_left_out_until_it_can(
    store: WatchedStore, caplog: pytest.LogCaptureFixture
):
    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            store.add_list(GARDEN)
            weed = store.put(task('weed', GARDEN.id))
            store.add_list(PANTRY)
            store.failures[GARDEN.id] = StoreError('no answer')
            await state.sync()

            assert await pending(subscription) == [ListAdded(PANTRY)]
            async with state.subscribe() as during:
                assert during.lists == (CHORES, ERRANDS, PANTRY)
            [warning] = _warnings(caplog)
            assert GARDEN.id in warning

            caplog.clear()
            del store.failures[GARDEN.id]
            await state.sync()

            assert await pending(subscription) == [ListAdded(GARDEN), TaskAdded(weed)]
            assert _warnings(caplog) == []

    asyncio.run(run())


def test_a_subscriber_sees_none_of_a_list_that_is_loading(store: WatchedStore):
    async def run():
        state = await load_state(store)
        store.add_list(GARDEN)
        weed = store.put(task('weed', GARDEN.id))
        store.hold_loads()
        syncing = asyncio.create_task(state.sync())
        _ = await store.loading.wait()

        async with state.subscribe() as during:
            assert during.lists == (CHORES, ERRANDS)
            assert during.open_tasks == ()
            store.release_loads()
            await syncing
            assert await pending(during) == [ListAdded(GARDEN), TaskAdded(weed)]

        async with state.subscribe() as after:
            assert after.lists == (CHORES, ERRANDS, GARDEN)
            assert after.open_tasks == (weed,)
            assert await pending(after) == []

    asyncio.run(run())


def test_a_sync_cancelled_while_it_loads_adds_nothing(store: WatchedStore):
    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            store.add_list(GARDEN)
            weed = store.put(task('weed', GARDEN.id))
            store.hold_loads()
            syncing = asyncio.create_task(state.sync())
            _ = await store.loading.wait()
            _ = syncing.cancel()
            with pytest.raises(asyncio.CancelledError):
                await syncing

            assert await pending(subscription) == []
            async with state.subscribe() as during:
                assert during.lists == (CHORES, ERRANDS)

            store.release_loads()
            async with asyncio.timeout(1):
                await state.sync()
            assert await pending(subscription) == [ListAdded(GARDEN), TaskAdded(weed)]

    asyncio.run(run())


def test_two_syncs_at_once_add_a_new_list_once(store: WatchedStore):
    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            store.add_list(GARDEN)
            weed = store.put(task('weed', GARDEN.id))
            store.loads.clear()
            _ = await asyncio.gather(state.sync(), state.sync())

            assert await pending(subscription) == [ListAdded(GARDEN), TaskAdded(weed)]
            assert store.loads == [GARDEN.id]

    asyncio.run(run())


def test_a_pass_that_adds_a_list_waits_for_the_pass_syncing_tasks(store: WatchedStore):
    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            store.lookups = 0
            store.hold()
            first = asyncio.create_task(state.sync())
            _ = await store.waiting.wait()
            store.add_list(GARDEN)
            weed = store.put(task('weed', GARDEN.id))
            second = asyncio.create_task(state.sync())
            await asyncio.sleep(0.01)
            assert store.lookups == 1

            store.release()
            await first
            await second

            assert await pending(subscription) == [ListAdded(GARDEN), TaskAdded(weed)]
            assert [list_id for list_id, _ in store.calls] == [CHORES.id, ERRANDS.id, CHORES.id, ERRANDS.id]

    asyncio.run(run())


def test_writing_and_subscribing_do_not_wait_for_the_lookup(store: WatchedStore):
    held = store.put(task('held'))

    async def run():
        state = await load_state(store)
        store.hold_lookup()
        syncing = asyncio.create_task(state.sync())
        _ = await store.looking.wait()

        async with asyncio.timeout(1):
            changed = await state.change(
                CHORES.id, held.uid, lambda current: replace(current, summary='Water'), if_match=held.etag
            )
            async with state.subscribe() as during:
                assert during.open_tasks == (changed,)

        store.release_lookup()
        await syncing

    asyncio.run(run())


def test_any_other_error_from_the_lookup_is_raised_and_the_next_sync_runs(store: WatchedStore):
    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            store.lookup_failure = RuntimeError('a bug')
            with pytest.raises(RuntimeError, match='a bug'):
                await state.sync()

            store.lookup_failure = None
            store.add_list(GARDEN)
            async with asyncio.timeout(1):
                await state.sync()
            assert await pending(subscription) == [ListAdded(GARDEN)]

    asyncio.run(run())


def test_the_lists_are_in_the_order_of_the_lookup(store: WatchedStore):
    async def run():
        state = await load_state(store)
        # Chores is made again at the end before the copy looks, so the lookup gives it last and it is still held.
        store.remove_list(CHORES.id)
        store.add_list(GARDEN)
        store.add_list(CHORES)
        await state.sync()

        async with state.subscribe() as after:
            assert after.lists == (ERRANDS, GARDEN, CHORES)

    asyncio.run(run())


def test_a_list_the_lookup_no_longer_gives_is_kept_last(store: WatchedStore):
    held = store.put(task('held'))

    async def run():
        state = await load_state(store)
        store.remove_list(CHORES.id)
        store.add_list(GARDEN)
        await state.sync()

        async with state.subscribe() as after:
            assert after.lists == (ERRANDS, GARDEN, CHORES)
            assert after.open_tasks == (held,)

    asyncio.run(run())


def test_the_changes_and_the_state_have_the_contracts_types(store: WatchedStore):
    """Checked by basedpyright, through the typed assignments."""
    changes: AsyncIterator[Change] = Changes()

    async def run():
        state = await load_state(store)
        feed: TaskFeed = state
        writer: TaskWriter = state
        assert (feed, writer) == (state, state)

    assert aiter(changes) is changes
    asyncio.run(run())
