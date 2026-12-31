"""Syncing when a JMAP event stream announces a change. The timing rules of the stream are here, and no HTTP."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from typing import Never

from calcify.model.changes import SyncCause
from calcify.sources.jmap_stream import EventName, JmapStreamError

_log = logging.getLogger(__name__)

_DEAD_SECONDS = 60
"""A stream that goes more than this long without an event, from its opening or its last event, is dead. An event that
arrives at the very instant the time runs out may not be read."""
_PROOF_SECONDS = 60
"""A stream proves healthy by an event at least this long after it opened."""
_FIRST_RETRY_SECONDS = 1
_MAX_RETRY_SECONDS = 60

type OpenStream = Callable[[], AbstractAsyncContextManager[AsyncIterator[EventName]]]


class _Waiting:
    """What the next sync is for. An opening outranks a ``state`` event, as it may stand for any change."""

    def __init__(self):
        self._some = asyncio.Event()
        self._cause = SyncCause.ANNOUNCEMENT

    def opened(self):
        self._cause = SyncCause.STREAM_OPENED
        self._some.set()

    def announced(self):
        self._some.set()

    async def take(self) -> SyncCause:
        """Wait until there is something to sync, and take all of it."""
        _ = await self._some.wait()
        self._some.clear()
        cause, self._cause = self._cause, SyncCause.ANNOUNCEMENT
        return cause


class JmapPush:
    """A ``ChangeSource`` that syncs when a stream opens and at each ``state`` event.

    A stream that ends, is dead or can't be opened is opened again, after a wait that doubles until a stream proves
    healthy.
    """

    def __init__(self, open_stream: OpenStream):
        self._open_stream = open_stream
        self._connected = False
        self._healthy = False
        self._retry_seconds = _FIRST_RETRY_SECONDS

    @property
    def connected(self) -> bool:
        """Whether a stream is open now."""
        return self._connected

    @property
    def healthy(self) -> bool:
        """Whether the stream that is open now has proved healthy."""
        return self._healthy

    async def run(self, sync: Callable[[SyncCause], Awaitable[None]]) -> Never:
        waiting = _Waiting()
        # Two tasks, so that the stream is read, and timed, while a sync runs.
        async with asyncio.TaskGroup() as tasks:
            _ = tasks.create_task(_sync_when_waiting(waiting, sync))
            await self._follow(waiting)

    async def _follow(self, waiting: _Waiting) -> Never:
        """Read one stream after another, with a wait in between."""
        while True:
            try:
                reason = await self._read(waiting)
            except JmapStreamError as error:
                reason = str(error)
            except Exception as error:
                _log.exception('unexpected error from the JMAP event stream')
                reason = type(error).__name__
            _log.warning('JMAP event stream: %s; connecting again in %d seconds', reason, self._retry_seconds)
            await asyncio.sleep(self._retry_seconds)
            self._retry_seconds = min(2 * self._retry_seconds, _MAX_RETRY_SECONDS)

    async def _read(self, waiting: _Waiting) -> str:
        """Read one stream until it ends or is dead, close it, and return which it was."""
        loop = asyncio.get_running_loop()
        async with self._open_stream() as events:
            opened = loop.time()
            self._connected = True
            waiting.opened()
            silence = asyncio.timeout(_DEAD_SECONDS)
            try:
                async with silence:
                    async for event in events:
                        silence.reschedule(loop.time() + _DEAD_SECONDS)
                        if event == 'state':
                            waiting.announced()
                        if loop.time() - opened >= _PROOF_SECONDS:
                            self._healthy = True
                            self._retry_seconds = _FIRST_RETRY_SECONDS
            except TimeoutError:
                # The stream may raise one of its own, which is not silence.
                if not silence.expired():
                    raise
                return f'no ping or state event for {_DEAD_SECONDS} seconds'
            finally:
                self._connected = self._healthy = False
        return 'the server ended it'


async def _sync_when_waiting(waiting: _Waiting, sync: Callable[[SyncCause], Awaitable[None]]) -> Never:
    """Sync once for all the openings and announcements since the last sync began."""
    while True:
        cause = await waiting.take()
        try:
            await sync(cause)
        except Exception:
            _log.exception('sync failed')
