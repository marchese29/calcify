"""When polling syncs, and what stops it. All on a virtual clock."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Coroutine
from contextlib import asynccontextmanager

import pytest

from calcify.sources import ChangeSource, Polling
from tests.support.virtual_time import VirtualTimeLoop

INTERVAL = 300
TAKES = 10
"""Seconds a sync takes, so that a test tells an interval from a sync's end apart from one from its start."""


def on_virtual_time(run: Coroutine[object, object, None]):
    asyncio.run(run, loop_factory=VirtualTimeLoop)


class Syncs:
    """A sync that takes ``TAKES`` seconds, and records when each call of it starts and when one is cancelled."""

    def __init__(self):
        self.starts: list[float] = []
        self.cancelled: list[float] = []

    async def __call__(self):
        self.starts.append(asyncio.get_running_loop().time())
        try:
            await asyncio.sleep(TAKES)
        except asyncio.CancelledError:
            self.cancelled.append(asyncio.get_running_loop().time())
            raise


class Flag:
    """A ``quickly`` that a test turns on and off."""

    def __init__(self, on: bool = False):
        self.on = on

    def __call__(self) -> bool:
        return self.on


@asynccontextmanager
async def polling(source: ChangeSource, syncs: Syncs) -> AsyncGenerator[None]:
    running = asyncio.create_task(source.run(syncs))
    try:
        yield
    finally:
        _ = running.cancel()
        _ = await asyncio.wait([running])


@pytest.mark.parametrize('interval', [1, 45, 60, 100, INTERVAL])
@pytest.mark.parametrize('given', [False, True], ids=['no function', 'never true'])
def test_each_sync_starts_an_interval_after_the_last_ended(interval: float, given: bool):
    async def run():
        syncs = Syncs()
        source = Polling(interval, Flag()) if given else Polling(interval)
        expected = [interval, 2 * interval + TAKES, 3 * interval + 2 * TAKES]

        async with polling(source, syncs):
            await asyncio.sleep(expected[-1] + 0.5)

        assert syncs.starts == expected

    on_virtual_time(run())


@pytest.mark.parametrize('interval, apart', [(INTERVAL, 45), (20, 20)])
def test_while_quick_syncs_are_45_seconds_apart_or_the_interval_if_shorter(interval: float, apart: float):
    async def run():
        syncs = Syncs()
        expected = [apart, 2 * apart + TAKES, 3 * apart + 2 * TAKES]

        async with polling(Polling(interval, Flag(on=True)), syncs):
            await asyncio.sleep(expected[-1] + 0.5)

        assert syncs.starts == expected

    on_virtual_time(run())


def test_turning_quick_cuts_short_a_wait_already_begun():
    async def run():
        syncs, quickly = Syncs(), Flag()

        async with polling(Polling(INTERVAL, quickly), syncs):
            await asyncio.sleep(100)
            quickly.on = True
            await asyncio.sleep(45)

        # The first check after 100 seconds is at 135.
        assert syncs.starts == [135]

    on_virtual_time(run())


def test_quick_only_between_two_checks_changes_nothing():
    async def run():
        syncs, quickly = Syncs(), Flag()

        async with polling(Polling(INTERVAL, quickly), syncs):
            await asyncio.sleep(50)
            quickly.on = True
            await asyncio.sleep(30)
            quickly.on = False
            await asyncio.sleep(INTERVAL)

        assert syncs.starts == [INTERVAL]

    on_virtual_time(run())


def test_once_no_longer_quick_the_next_sync_waits_for_the_whole_interval():
    async def run():
        syncs, quickly = Syncs(), Flag(on=True)

        async with polling(Polling(INTERVAL, quickly), syncs):
            await asyncio.sleep(50)
            quickly.on = False
            await asyncio.sleep(INTERVAL + TAKES)

        # The first sync ended at 45 + 10.
        assert syncs.starts == [45, 55 + INTERVAL]

    on_virtual_time(run())


def test_an_error_is_logged_and_polling_goes_on(caplog: pytest.LogCaptureFixture):
    error = RuntimeError('a bug in sync')

    class FailingOnce(Syncs):
        async def __call__(self):
            await super().__call__()
            if len(self.starts) == 1:
                raise error

    async def run():
        syncs = FailingOnce()

        async with polling(Polling(INTERVAL), syncs):
            await asyncio.sleep(2 * INTERVAL + TAKES + 0.5)

        assert syncs.starts == [INTERVAL, 2 * INTERVAL + TAKES]

    on_virtual_time(run())

    [record] = [record for record in caplog.records if record.name.startswith('calcify.')]
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None and record.exc_info[1] is error
    assert 'Traceback' in caplog.text


@pytest.mark.parametrize('after', [100, INTERVAL + 1], ids=['while it waits', 'during a sync'])
def test_cancelling_ends_it(after: float):
    async def run():
        syncs = Syncs()
        running = asyncio.create_task(Polling(INTERVAL).run(syncs))
        await asyncio.sleep(after)
        before = list(syncs.starts)

        _ = running.cancel()
        _ = await asyncio.wait([running])
        assert running.cancelled()
        assert syncs.cancelled == [after] * len(before)

        await asyncio.sleep(2 * INTERVAL)
        assert syncs.starts == before

    on_virtual_time(run())
