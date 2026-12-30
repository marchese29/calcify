"""How each subscriber reads its changes."""

import asyncio

import pytest

from calcify.model.changes import SyncFinished, TaskAdded
from calcify.state import MAX_PENDING_CHANGES, load_state
from tests.state.helpers import CHORES, WatchedStore, everything, pending, task


@pytest.fixture
def store() -> WatchedStore:
    return WatchedStore([CHORES])


def test_every_subscriber_gets_every_change_until_it_leaves(store: WatchedStore):
    async def run():
        state = await load_state(store)
        async with state.subscribe() as staying:
            async with state.subscribe() as leaving:
                first = store.put(task('first'))
                await state.sync()
                assert await pending(staying) == [TaskAdded(first)]
                assert await pending(leaving) == [TaskAdded(first)]

            second = store.put(task('second'))
            await state.sync()
            assert await pending(staying) == [TaskAdded(second)]
            with pytest.raises(StopAsyncIteration):
                _ = await anext(leaving.changes)

    asyncio.run(run())


def test_a_wait_that_times_out_loses_nothing(store: WatchedStore):
    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            with pytest.raises(TimeoutError):
                async with asyncio.timeout(0.01):
                    _ = await anext(subscription.changes)

            added = store.put(task('added'))
            await state.sync()
            assert await pending(subscription) == [TaskAdded(added)]

    asyncio.run(run())


def test_a_full_queue_is_still_read(store: WatchedStore):
    async def run():
        state = await load_state(store)
        async with state.subscribe() as subscription:
            # With the pass's `SyncFinished`, the queue is full.
            added = {TaskAdded(store.put(task(str(number)))) for number in range(MAX_PENDING_CHANGES - 1)}
            await state.sync()

            *changes, finished = await everything(subscription)
            assert len(changes) == MAX_PENDING_CHANGES - 1
            assert set(changes) == added
            assert isinstance(finished, SyncFinished)

    asyncio.run(run())


def test_a_subscriber_that_falls_behind_is_ended(store: WatchedStore):
    async def run():
        state = await load_state(store)
        async with state.subscribe() as behind, state.subscribe() as keeping_up:
            # With the pass's `SyncFinished`, the queue is full.
            for number in range(MAX_PENDING_CHANGES - 1):
                _ = store.put(task(str(number)))
            await state.sync()
            assert len(await everything(keeping_up)) == MAX_PENDING_CHANGES

            one_more = store.put(task('one more'))
            await state.sync()

            assert await pending(keeping_up) == [TaskAdded(one_more)]

            after_the_end = store.put(task('after the end'))
            await state.sync()
            assert await pending(keeping_up) == [TaskAdded(after_the_end)]

            with pytest.raises(StopAsyncIteration):
                _ = await anext(behind.changes)
            async with state.subscribe() as again:
                assert len(again.open_tasks) == MAX_PENDING_CHANGES + 1
                assert one_more in again.open_tasks
                assert after_the_end in again.open_tasks

    asyncio.run(run())
