"""One subscriber's queue of changes."""

import asyncio
from typing import Self


class Changes[T]:
    """The changes one subscriber has yet to read, ended if more than ``limit`` of them wait.

    Not an async generator: cancelling a wait finishes one, so a reader that waits with a timeout would lose its stream.
    """

    def __init__(self, limit: int):
        # The limit is checked in `put`: to a `Queue`, a size of zero means no limit.
        self._limit = limit
        self._queue: asyncio.Queue[T] = asyncio.Queue()

    def __aiter__(self) -> Self:
        return self

    async def __anext__(self) -> T:
        try:
            return await self._queue.get()
        except asyncio.QueueShutDown:
            raise StopAsyncIteration from None

    def put(self, change: T):
        """Queue a change, unless the subscriber has been ended."""
        if self._queue.qsize() >= self._limit:
            self.end()
        try:
            self._queue.put_nowait(change)
        except asyncio.QueueShutDown:
            pass

    def end(self):
        """Drop what is queued, and stop the iteration."""
        self._queue.shutdown(immediate=True)
