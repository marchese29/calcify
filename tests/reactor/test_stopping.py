"""Deleting or cancelling an open instance stops its chore (design doc 6.7), on a real local copy."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace

import pytest

from calcify.model.tasks import Task, TaskStatus, TaskUid
from tests.reactor.helpers import (
    BARRIER,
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

type Stop = Callable[[World, RefusingStore, Task], Awaitable[None]]


async def _delete(world: World, _store: RefusingStore, task: Task):
    await world.state.delete(task.list_id, task.uid, if_match=task.etag)


async def _delete_elsewhere(world: World, store: RefusingStore, task: Task):
    store.remove(task.list_id, task.uid)
    await world.sync()


async def _cancel_elsewhere(world: World, store: RefusingStore, task: Task):
    _ = store.put(replace(task, status=TaskStatus.CANCELLED))
    await world.sync()


STOPS = pytest.mark.parametrize(
    'stop', [_delete, _delete_elsewhere, _cancel_elsewhere], ids=lambda stop: stop.__name__.removeprefix('_')
)


def open_instances(world: World) -> list[TaskUid]:
    return [task.uid for task in world.state.tasks() if task.template_id == 'bins' and task.is_open]


def written(store: RefusingStore) -> tuple[list[str], list[TaskUid], list[TaskUid]]:
    """The creates, updates and deletes, without those that ``World.settle`` makes."""
    creates = [str(template_id) for template_id in store.creates if template_id != BARRIER]
    updates = [uid for uid in store.updates if not uid.startswith(BARRIER)]
    return creates, updates, store.deletes


async def two_passes(world: World):
    await world.sync()
    await world.sync()


@STOPS
@pytest.mark.parametrize('restarted', [False, True], ids=['running', 'restarted'])
@pytest.mark.parametrize('follows', [False, True], ids=['no predecessor', 'a follow-up'])
def test_stopping_the_open_instance_stops_the_chore(stop: Stop, restarted: bool, follows: bool):
    async def run():
        world, store = await real_world(made_from('bins', create('bins')))
        async with started(world):
            if follows:
                await complete_bin(world)
                instance = follow_ups(world)['bins']
            else:
                instance = await world.add('bin', 'bins')
            # A pass that began after the completion saves the checkpoint.
            await world.sync()
            assert world.checkpoint.at == SAVED
            store.creates.clear()
            store.updates.clear()

            await stop(world, store, instance)
            await two_passes(world)

        if restarted:
            world.actions = RealActions(world)
            async with started(world):
                await two_passes(world)

        assert open_instances(world) == []
        assert written(store) == ([], [], [instance.uid] if stop is _delete else [])

    asyncio.run(run())


@STOPS
def test_stopping_one_of_two_instances_leaves_the_other_running(stop: Stop):
    async def run():
        world, store = await real_world(made_from('bins', create('bins')))
        async with started(world):
            stopped = await world.add('bin', 'bins')
            other = await world.add('other bin', 'bins')
            await world.sync()

            await stop(world, store, stopped)
            await two_passes(world)
            assert open_instances(world) == [other.uid]
            assert world.held(other.uid) == other

            _ = await world.complete(other.uid)
            await world.settle()

            assert open_instances(world) == [follow_ups(world, other.uid)['bins'].uid]

    asyncio.run(run())
