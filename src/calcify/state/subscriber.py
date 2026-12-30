"""One subscriber's queue of changes."""

import asyncio
from typing import Self

from calcify.model.changes import TaskChange

MAX_PENDING_CHANGES = 1000


class Changes:
    """The changes one subscriber has yet to read, ended if it falls too far behind.

    Not an async generator: cancelling a wait finishes one, so a reader that waits with a timeout would lose its stream.
    """

    def __init__(self):
        self._queue: asyncio.Queue[TaskChange] = asyncio.Queue(MAX_PENDING_CHANGES)

    def __aiter__(self) -> Self:
        return self

    async def __anext__(self) -> TaskChange:
        try:
            return await self._queue.get()
        except asyncio.QueueShutDown:
            raise StopAsyncIteration from None

    def put(self, change: TaskChange):
        """Queue a change, unless the subscriber has been ended."""
        try:
            self._queue.put_nowait(change)
        except asyncio.QueueFull:
            self.end()
        except asyncio.QueueShutDown:
            pass

    def end(self):
        """Drop what is queued, and stop the iteration."""
        self._queue.shutdown(immediate=True)
