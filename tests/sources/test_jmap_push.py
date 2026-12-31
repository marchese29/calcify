"""When the push source syncs, connects again and counts a stream as healthy. All on a virtual clock."""

import asyncio
import itertools
import logging
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass

import pytest

from calcify.model.changes import SyncCause
from calcify.sources import JmapPush
from calcify.sources.jmap_stream import EventName, JmapStreamError
from tests.sources.helpers import Syncs, now, on_virtual_time, running
from tests.support.account import warnings


@dataclass(frozen=True)
class Stream:
    """What one connection does."""

    events: Sequence[tuple[float, EventName]] = ()
    """Each with the seconds since the one before it, or since the opening."""
    ends_after: float | None = None
    """Seconds after the last event at which the stream ends. ``None``: it says nothing more and stays open."""
    error: Exception | None = None
    """Raised where the stream would end."""
    refusal: Exception | None = None
    """Raised instead of opening."""
    opens_after: float = 0


REFUSED = Stream(refusal=JmapStreamError('connection refused'))
SILENT = Stream()
CLOSED = Stream(ends_after=0)
ANNOUNCES_AND_CLOSES = Stream(events=[(0, 'state')], ends_after=0)


def pings(count: int, ends_after: float | None = None) -> Stream:
    ping: tuple[float, EventName] = (30, 'ping')
    return Stream(events=[ping] * count, ends_after=ends_after)


class Server:
    """An opener that gives the streams in order, the last one over and over, and records what happens to them."""

    def __init__(self, *streams: Stream):
        self._streams = streams
        self.opened: list[float] = []
        self.log: list[tuple[str, float]] = []
        """Each attempt to connect and each close, in order."""

    @property
    def attempts(self) -> list[float]:
        return [at for what, at in self.log if what == 'connect']

    @property
    def closed(self) -> list[float]:
        return [at for what, at in self.log if what == 'close']

    @asynccontextmanager
    async def __call__(self) -> AsyncGenerator[AsyncGenerator[EventName]]:
        stream = self._streams[min(len(self.attempts), len(self._streams) - 1)]
        self.log.append(('connect', now()))
        await asyncio.sleep(stream.opens_after)
        if stream.refusal is not None:
            raise stream.refusal
        self.opened.append(now())
        try:
            yield self._events(stream)
        finally:
            self.log.append(('close', now()))

    async def _events(self, stream: Stream) -> AsyncGenerator[EventName]:
        for after, event in stream.events:
            await asyncio.sleep(after)
            yield event
        if stream.error is not None:
            raise stream.error
        if stream.ends_after is None:
            _ = await asyncio.sleep(float('inf'))
        else:
            await asyncio.sleep(stream.ends_after)


def run_for(seconds: float, server: Server, syncs: Syncs | None = None) -> Syncs:
    """Run a source on ``server`` for ``seconds`` of virtual time."""
    syncs = syncs or Syncs()

    async def run():
        async with running(JmapPush(server), syncs):
            await asyncio.sleep(seconds)

    on_virtual_time(run())
    return syncs


def waits(server: Server) -> list[float]:
    """The time from each stream's end, or refusal, to the next attempt, for streams that take no time."""
    return [later - earlier for earlier, later in itertools.pairwise(server.attempts)]


def test_each_opening_and_state_event_is_synced_and_no_ping():
    server = Server(Stream(events=[(10, 'ping'), (10, 'state'), (10, 'ping'), (10, 'state')]))

    syncs = run_for(45, server)

    assert syncs.starts == [0, 20, 40]
    assert syncs.causes == [SyncCause.STREAM_OPENED, SyncCause.ANNOUNCEMENT, SyncCause.ANNOUNCEMENT]


def test_announcements_during_a_sync_lead_to_one_more():
    server = Server(
        Stream(events=[(10, 'state'), (1, 'state'), (1, 'state')], ends_after=1),
        Stream(events=[(1, 'state')]),
    )

    syncs = run_for(70, server, Syncs(takes=30))

    assert server.opened == [0, 14]
    assert syncs.starts == [0, 30]
    assert syncs.ends == [30, 60]
    # The second is for an opening among the announcements.
    assert syncs.causes == [SyncCause.STREAM_OPENED, SyncCause.STREAM_OPENED]


@pytest.mark.parametrize(
    'streams, second',
    [
        ((Stream(events=[(1, 'state'), (1, 'state')]),), SyncCause.ANNOUNCEMENT),
        ((Stream(events=[(1, 'state')], ends_after=1), Stream(events=[(1, 'state')])), SyncCause.STREAM_OPENED),
    ],
    ids=['announcements only', 'an announcement and then an opening'],
)
def test_what_waits_for_a_sync_gives_it_one_cause(streams: tuple[Stream, ...], second: SyncCause):
    syncs = run_for(45, Server(*streams), Syncs(takes=30))

    assert syncs.causes == [SyncCause.STREAM_OPENED, second]


def test_an_announcement_after_an_opening_was_synced_is_the_cause_of_its_own_sync():
    server = Server(Stream(ends_after=5), Stream(events=[(5, 'state')]))

    syncs = run_for(20, server)

    assert syncs.causes == [SyncCause.STREAM_OPENED, SyncCause.STREAM_OPENED, SyncCause.ANNOUNCEMENT]


def test_a_change_made_while_the_stream_was_down_is_synced_when_it_opens_again():
    server = Server(Stream(ends_after=5), REFUSED, SILENT)

    syncs = run_for(30, server)

    assert syncs.starts == [0, 8]


@pytest.mark.parametrize(
    'stream, died',
    [(SILENT, 60), (Stream(events=[(30, 'ping')]), 90), (Stream(events=[(30, 'state')]), 90)],
    ids=['from the opening', 'after a ping', 'after a state event'],
)
def test_a_silent_stream_is_closed_before_another_is_opened(
    stream: Stream, died: float, caplog: pytest.LogCaptureFixture
):
    server = Server(stream, SILENT)

    _ = run_for(died + 2, server)

    assert server.log[:3] == [('connect', 0), ('close', died), ('connect', died + 1)]
    reason = 'no ping or state event for 60 seconds'
    assert warnings(caplog) == [f'JMAP event stream: {reason}; connecting again in 1 seconds']


@pytest.mark.parametrize('takes', [0, 600], ids=['quick syncs', 'a sync of 10 minutes'])
def test_a_ping_every_30_seconds_keeps_the_stream_open(takes: float):
    server = Server(pings(121))

    _ = run_for(3600, server, Syncs(takes))

    assert server.log == [('connect', 0), ('close', 3600)]


@pytest.mark.parametrize(
    'stream, reason',
    [
        (REFUSED, 'connection refused'),
        (CLOSED, 'the server ended it'),
        (Stream(error=JmapStreamError('it broke')), 'it broke'),
    ],
    ids=['refused', 'ended', 'broken'],
)
def test_the_waits_double_up_to_60_seconds(stream: Stream, reason: str, caplog: pytest.LogCaptureFixture):
    server = Server(stream)

    _ = run_for(190, server)

    expected = [1, 2, 4, 8, 16, 32, 60, 60]
    assert waits(server) == expected
    assert warnings(caplog)[: len(expected)] == [
        f'JMAP event stream: {reason}; connecting again in {wait} seconds' for wait in expected
    ]
    assert all(record.levelno == logging.WARNING and record.exc_info is None for record in caplog.records)


@pytest.mark.parametrize(
    'stream, wait',
    [
        (pings(2, ends_after=0), 1),
        (Stream(events=[(30, 'ping'), (30, 'state')], ends_after=0), 1),
        (Stream(events=[(30, 'ping'), (29, 'state')], ends_after=10), 4),
        (Stream(events=[(59, 'ping')], ends_after=0), 4),
        (SILENT, 4),
        (CLOSED, 4),
    ],
    ids=[
        'ping at 60',
        'state at 60',
        'event at 59, open past 60',
        'ping at 59',
        'silence',
        'an opening alone',
    ],
)
def test_only_an_event_60_seconds_after_opening_resets_the_wait(stream: Stream, wait: float):
    server = Server(REFUSED, REFUSED, stream, REFUSED)

    _ = run_for(200, server)

    assert server.attempts[3] - server.closed[0] == wait


@pytest.mark.parametrize('stream', [CLOSED, ANNOUNCES_AND_CLOSES], ids=['without an event', 'after a state event'])
def test_a_server_that_closes_each_stream_at_once(stream: Stream):
    server = Server(stream)

    syncs = run_for(600, server)

    assert len(server.attempts) <= 15
    events = len(stream.events) * len(server.opened)
    assert len(syncs.starts) <= len(server.opened) + events


def test_a_server_that_refuses_every_stream_causes_no_sync():
    server = Server(REFUSED)

    syncs = run_for(600, server)

    assert len(server.attempts) == 15
    assert syncs.starts == []


@pytest.mark.parametrize(
    'stream, connected',
    [(Stream(opens_after=10), False), (REFUSED, False), (SILENT, True), (CLOSED, False)],
    ids=['while it opens', 'refused', 'open', 'ended'],
)
def test_connected_while_a_stream_is_open(stream: Stream, connected: bool):
    async def run():
        source = JmapPush(Server(stream))
        assert not source.connected

        async with running(source, Syncs()):
            await asyncio.sleep(0.5)

            assert source.connected == connected

        assert not source.connected

    on_virtual_time(run())


def test_healthy_from_the_proof_until_the_stream_ends():
    server = Server(pings(2, ends_after=30), pings(2), SILENT)

    async def run():
        source = JmapPush(server)
        seen: dict[float, bool] = {}
        assert not source.healthy

        async with running(source, Syncs()):
            # The first stream has its second ping at 60 and ends at 90. The second opens at 91, has it at 151 and is
            # dead at 211.
            for at in [59, 61, 89, 90.5, 92, 150, 152, 210, 211.5]:
                await asyncio.sleep(at - now())
                seen[at] = source.healthy

        assert seen == {
            59: False,
            61: True,
            89: True,
            90.5: False,
            92: False,
            150: False,
            152: True,
            210: True,
            211.5: False,
        }

    on_virtual_time(run())


def test_a_sync_that_raises_is_logged_and_the_next_announcement_syncs_again(caplog: pytest.LogCaptureFixture):
    error = RuntimeError('a bug in sync')

    class FailingOnce(Syncs):
        async def __call__(self, cause: SyncCause):
            await super().__call__(cause)
            if len(self.starts) == 1:
                raise error

    server = Server(Stream(events=[(10, 'state')]))

    syncs = run_for(20, server, FailingOnce())

    assert syncs.starts == [0, 10]
    [record] = caplog.records
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None and record.exc_info[1] is error


@pytest.mark.parametrize(
    'failing',
    [
        Stream(refusal=RuntimeError('a bug')),
        Stream(error=RuntimeError('a bug')),
        Stream(error=TimeoutError('not from the silence')),
    ],
    ids=['from the opener', 'from the stream', 'a timeout from the stream'],
)
def test_an_unexpected_error_is_logged_and_the_source_connects_again(failing: Stream, caplog: pytest.LogCaptureFixture):
    error = failing.refusal or failing.error
    server = Server(failing, SILENT)

    _ = run_for(2, server)

    assert server.attempts == [0, 1]
    logged, warned = caplog.records
    assert logged.levelno == logging.ERROR
    assert logged.exc_info is not None and logged.exc_info[1] is error
    assert warned.levelno == logging.WARNING and warned.exc_info is None


@pytest.mark.parametrize(
    'stream, takes, after, cancelled_syncs',
    [
        (REFUSED, 0, 0.5, []),
        (Stream(opens_after=10), 0, 5, []),
        (SILENT, 0, 5, []),
        (SILENT, 100, 5, [5]),
    ],
    ids=['while it waits to connect', 'while it opens', 'while it reads', 'during a sync'],
)
def test_cancelling_ends_it(stream: Stream, takes: float, after: float, cancelled_syncs: list[float]):
    async def run():
        server, syncs = Server(stream), Syncs(takes)
        running = asyncio.create_task(JmapPush(server).run(syncs))
        await asyncio.sleep(after)

        _ = running.cancel()
        _ = await asyncio.wait([running])

        assert running.cancelled()
        assert asyncio.all_tasks() == {asyncio.current_task()}
        assert len(server.closed) == len(server.opened)
        assert syncs.cancelled == cancelled_syncs

    on_virtual_time(run())
