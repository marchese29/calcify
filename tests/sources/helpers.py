"""What the tests of the change sources share on the virtual clock."""

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable, Coroutine
from contextlib import asynccontextmanager

from calcify.model.changes import SyncCause
from calcify.sources import ChangeSource
from tests.support.virtual_time import VirtualTimeLoop


def on_virtual_time(run: Coroutine[object, object, None]):
    asyncio.run(run, loop_factory=VirtualTimeLoop)


def now() -> float:
    return asyncio.get_running_loop().time()


class Syncs:
    """A sync that records when each call of it starts, ends and is cancelled."""

    def __init__(self, takes: float = 0):
        self.takes = takes
        self.starts: list[float] = []
        self.ends: list[float] = []
        self.cancelled: list[float] = []
        self.causes: list[SyncCause] = []

    async def __call__(self, cause: SyncCause):
        self.causes.append(cause)
        self.starts.append(now())
        try:
            await asyncio.sleep(self.takes)
        except asyncio.CancelledError:
            self.cancelled.append(now())
            raise
        self.ends.append(now())


@asynccontextmanager
async def running(source: ChangeSource, sync: Callable[[SyncCause], Awaitable[None]]) -> AsyncGenerator[None]:
    task = asyncio.create_task(source.run(sync))
    try:
        yield
    finally:
        _ = task.cancel()
        _ = await asyncio.wait([task])
