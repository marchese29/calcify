"""The event loop with a virtual clock."""

import asyncio

import pytest

from tests.support.virtual_time import VirtualTimeLoop


def test_an_hours_sleep_moves_its_time_by_an_hour():
    async def run():
        clock = asyncio.get_running_loop().time
        began = clock()

        await asyncio.sleep(3600)

        assert clock() - began == 3600

    asyncio.run(run(), loop_factory=VirtualTimeLoop)


def test_timers_fire_in_order_each_at_its_own_time():
    async def run():
        loop = asyncio.get_running_loop()
        fired: list[float] = []
        # The last is further off than the longest wait the loop asks its selector for.
        for delay in (30, 1, 200_000, 7):
            _ = loop.call_later(delay, lambda: fired.append(loop.time()))

        await asyncio.sleep(300_000)

        assert fired == [1, 7, 30, 200_000]

    asyncio.run(run(), loop_factory=VirtualTimeLoop)


def test_a_wait_that_nothing_can_end_raises():
    async def run():
        _ = await asyncio.Event().wait()

    with pytest.raises(RuntimeError, match='nothing is left'):
        asyncio.run(run(), loop_factory=VirtualTimeLoop)
