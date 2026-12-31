"""Whether the reactor says that a step waits to be tried again."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace

import pytest

from calcify.reactor import COUNT_APART, MAX_TRIES
from tests.reactor.helpers import (
    World,
    complete_bin,
    create,
    follow_ups,
    made_from,
    real_world,
    running,
    started,
    template,
)


async def succeed(world: World):
    world.actions.failing.clear()
    await world.sync()


async def drop(world: World):
    _ = await world.reopen('bin')
    await world.sync()


async def give_up(world: World):
    for _ in range(MAX_TRIES):
        world.began += COUNT_APART
        await world.sync()


@pytest.mark.parametrize('end', [succeed, drop, give_up])
def test_a_triggers_steps_wait_until_the_last_is_over(end: Callable[[World], Awaitable[None]]):
    async def run():
        async with running() as world:
            world.definitions.add(template('bins', 'next', 'follow-up'))
            world.actions.failing = {'next', 'follow-up'}
            assert not world.reactor.step_waits

            await complete_bin(world)
            assert world.reactor.step_waits

            world.actions.failing = {'follow-up'}
            await world.sync()
            assert world.reactor.step_waits

            await end(world)
            assert not world.reactor.step_waits

    asyncio.run(run())


def test_a_step_of_an_un_completing_waits():
    async def run():
        world, store = await real_world(template('other'), made_from('bins', create('other')))
        async with started(world):
            await complete_bin(world)
            store.down_deletes = {follow_ups(world)['other'].uid}
            assert not world.reactor.step_waits

            _ = await world.reopen('bin')
            await world.settle()
            assert world.reactor.step_waits

            store.down_deletes.clear()
            await world.sync()
            assert not world.reactor.step_waits

    asyncio.run(run())


def test_a_step_of_a_template_edit_waits():
    async def run():
        bins = replace(made_from('bins', create('bins')), apply_edits_to_open_instances=True)
        world, store = await real_world(bins)
        async with started(world):
            _ = await world.add('one', 'bins')
            store.down = {'one'}
            assert not world.reactor.step_waits

            world.edit(replace(bins, summary='New'))
            await world.settle()
            assert world.reactor.step_waits

            store.down.clear()
            await world.sync()
            assert not world.reactor.step_waits

    asyncio.run(run())
