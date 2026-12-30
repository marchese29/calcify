"""Syncing on a timer, which works with every server."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Never

_log = logging.getLogger(__name__)


class Polling:
    """A ``ChangeSource`` that syncs after every interval."""

    def __init__(self, interval_seconds: float):
        self._interval_seconds = interval_seconds

    async def run(self, sync: Callable[[], Awaitable[None]]) -> Never:
        """Wait, sync and repeat. The interval runs from the end of one sync to the start of the next."""
        while True:
            await asyncio.sleep(self._interval_seconds)
            try:
                await sync()
            except Exception:
                # Keep polling: stopping would leave calcify serving old tasks for good.
                _log.exception('sync failed')
