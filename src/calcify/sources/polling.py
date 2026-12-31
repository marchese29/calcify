"""Syncing on a timer, which works with every server."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Never

from calcify.model.changes import SyncCause

_log = logging.getLogger(__name__)

_QUICK_SECONDS = 45
"""The longest wait between two checks, and so between two syncs while polling quickly."""


class Polling:
    """A ``ChangeSource`` that syncs after every interval, or sooner while ``quickly`` says so."""

    def __init__(self, interval_seconds: float, quickly: Callable[[], bool] = lambda: False):
        self._interval_seconds = interval_seconds
        self._quickly = quickly

    async def run(self, sync: Callable[[SyncCause], Awaitable[None]]) -> Never:
        """Wait, sync and repeat. The interval runs from the end of one sync to the start of the next."""
        while True:
            await self._wait()
            try:
                await sync(SyncCause.POLL)
            except Exception:
                # Keep polling: stopping would leave calcify serving old tasks for good.
                _log.exception('sync failed')

    async def _wait(self):
        """Return when the interval has passed, or at the first check at which ``quickly`` is true."""
        loop = asyncio.get_running_loop()
        due = loop.time() + self._interval_seconds
        while True:
            await asyncio.sleep(min(due - loop.time(), _QUICK_SECONDS))
            if loop.time() >= due or self._quickly():
                return
