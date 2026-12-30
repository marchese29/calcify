"""Reading every held task."""

import asyncio

from calcify.model.changes import TaskAdded
from calcify.model.ports import TaskReader
from calcify.model.tasks import TaskStatus
from calcify.state import load_state
from tests.state.helpers import CHORES, ERRANDS, WatchedStore, pending, task


def test_it_gives_every_held_task_of_every_list():
    store = WatchedStore()
    held = {
        store.put(task('same')),
        store.put(task('done', status=TaskStatus.COMPLETED)),
        store.put(task('same', ERRANDS.id)),
        store.put(task('skipped', ERRANDS.id, TaskStatus.CANCELLED)),
    }

    async def run():
        # The annotation is checked by basedpyright.
        reader: TaskReader = await load_state(store)

        tasks = reader.tasks()

        assert len(tasks) == len(held)
        assert set(tasks) == held

    asyncio.run(run())


def test_with_a_subscription_it_misses_and_repeats_no_write():
    store = WatchedStore([CHORES])

    async def run():
        state = await load_state(store)
        before = await state.create(task('before'))
        async with state.subscribe() as subscription:
            tasks = state.tasks()
            later = await state.create(task('later'))

            assert tasks == (before,)
            assert await pending(subscription) == [TaskAdded(later)]

    asyncio.run(run())
