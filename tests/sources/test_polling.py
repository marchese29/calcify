"""When polling syncs, and what stops it."""

import asyncio
import logging

import pytest

from calcify.sources import ChangeSource, Polling

SHORT = 0.02
LONG = 3600
LIMIT = 10
"""Seconds to wait for something that should happen. Generous, so that a slow machine can't fail a test."""


def test_the_first_sync_waits_for_the_interval():
    async def run():
        synced = asyncio.Event()

        async def sync():
            synced.set()

        source: ChangeSource = Polling(LONG)
        _polling = asyncio.create_task(source.run(sync))

        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.05):
                _ = await synced.wait()

    asyncio.run(run())


def test_it_syncs_again_and_again():
    async def run():
        syncs: asyncio.Queue[None] = asyncio.Queue()

        async def sync():
            syncs.put_nowait(None)

        _polling = asyncio.create_task(Polling(SHORT).run(sync))

        async with asyncio.timeout(LIMIT):
            for _ in range(3):
                await syncs.get()

    asyncio.run(run())


def test_a_slow_sync_is_followed_by_a_whole_interval():
    async def run():
        clock = asyncio.get_running_loop().time
        events: list[tuple[str, float]] = []
        ended: asyncio.Queue[None] = asyncio.Queue()

        async def sync():
            events.append(('start', clock()))
            await asyncio.sleep(3 * SHORT)
            events.append(('end', clock()))
            ended.put_nowait(None)

        began = clock()
        _polling = asyncio.create_task(Polling(SHORT).run(sync))
        async with asyncio.timeout(LIMIT):
            for _ in range(3):
                await ended.get()

        seen = events[:6]
        assert [name for name, _ in seen] == ['start', 'end'] * 3
        ends = [began, *(at for name, at in seen if name == 'end')]
        starts = [at for name, at in seen if name == 'start']
        assert all(start - end >= SHORT for end, start in zip(ends, starts))

    asyncio.run(run())


def test_an_error_is_logged_and_polling_goes_on(caplog: pytest.LogCaptureFixture):
    error = RuntimeError('a bug in sync')

    async def run():
        syncs: asyncio.Queue[None] = asyncio.Queue()

        async def sync():
            syncs.put_nowait(None)
            if syncs.qsize() == 1:
                raise error

        _polling = asyncio.create_task(Polling(SHORT).run(sync))

        async with asyncio.timeout(LIMIT):
            while syncs.qsize() < 2:
                await asyncio.sleep(SHORT)

    asyncio.run(run())

    [record] = [record for record in caplog.records if record.name.startswith('calcify.')]
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None and record.exc_info[1] is error
    assert 'Traceback' in caplog.text


def test_cancelling_while_it_waits_ends_it():
    async def run():
        async def sync():
            pass

        polling = asyncio.create_task(Polling(LONG).run(sync))
        await asyncio.sleep(SHORT)

        _ = polling.cancel()
        _ = await asyncio.wait([polling], timeout=LIMIT)

        assert polling.cancelled()

    asyncio.run(run())


def test_cancelling_during_a_sync_cancels_the_sync():
    async def run():
        syncing = asyncio.Event()
        cancelled = asyncio.Event()

        async def sync():
            syncing.set()
            try:
                _ = await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.set()
                raise

        polling = asyncio.create_task(Polling(SHORT).run(sync))
        async with asyncio.timeout(LIMIT):
            _ = await syncing.wait()

        _ = polling.cancel()
        _ = await asyncio.wait([polling], timeout=LIMIT)

        assert polling.cancelled()
        assert cancelled.is_set()

    asyncio.run(run())
