"""Loading the local copy."""

import asyncio

import pytest

from calcify.model.ports import StoreError, TaskFeed
from calcify.model.tasks import TaskStatus
from calcify.state import load_state
from tests.state.helpers import CHORES, ERRANDS, WatchedStore, task


def test_a_subscription_starts_with_the_lists_and_their_open_tasks():
    store = WatchedStore()
    open_tasks = {store.put(task('a')), store.put(task('b', ERRANDS.id))}
    _ = store.put(task('done', status=TaskStatus.COMPLETED))
    _ = store.put(task('skipped', ERRANDS.id, TaskStatus.CANCELLED))

    async def run():
        feed: TaskFeed = await load_state(store)
        async with feed.subscribe() as subscription:
            assert subscription.lists == (CHORES, ERRANDS)
            assert len(subscription.open_tasks) == len(open_tasks)
            assert set(subscription.open_tasks) == open_tasks

    asyncio.run(run())


def test_loading_from_an_unreachable_store_raises():
    store = WatchedStore()
    store.reachable = False

    with pytest.raises(StoreError):
        _ = asyncio.run(load_state(store))


def test_loading_raises_when_one_list_fails():
    store = WatchedStore()
    store.failures[ERRANDS.id] = StoreError('no answer')

    with pytest.raises(StoreError):
        _ = asyncio.run(load_state(store))
