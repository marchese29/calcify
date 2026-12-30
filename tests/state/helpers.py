"""What the tests of the local copy share."""

import asyncio
from collections.abc import Callable, Sequence

from calcify.model.changes import Change, SyncFinished
from calcify.model.ports import DeltaSync, FullSync, Subscription, SyncToken
from calcify.model.tasks import ListId, Task, TaskList, TaskStatus
from tests.support.task_store import InMemoryTaskStore

CHORES = TaskList('chores', 'Chores')
ERRANDS = TaskList('errands', 'Errands')


def task(uid: str, list_id: ListId = CHORES.id, status: TaskStatus = TaskStatus.NEEDS_ACTION) -> Task:
    return Task(list_id=list_id, uid=uid, etag='', summary=f'Task {uid}', status=status)


async def pending(subscription: Subscription) -> list[Change]:
    """The task and list changes that are ready to be read."""
    return [change for change in await everything(subscription) if not isinstance(change, SyncFinished)]


async def everything(subscription: Subscription) -> list[Change]:
    """Every change that is ready to be read, ``SyncFinished`` too."""
    changes: list[Change] = []
    try:
        while True:
            async with asyncio.timeout(0.01):
                changes.append(await anext(subscription.changes))
    except TimeoutError:
        return changes


class WatchedStore(InMemoryTaskStore):
    """Records what the reads and writes are asked, can hold their answers back, and can make them fail."""

    def __init__(self, lists: Sequence[TaskList] = (CHORES, ERRANDS)):
        super().__init__(lists)
        self.calls: list[tuple[ListId, SyncToken]] = []
        """The list and token of every ``sync`` call."""
        self.latest: dict[ListId, SyncToken] = {}
        """The token of each list's latest result."""
        self.failures: dict[ListId, Exception] = {}
        """What reading a list raises."""
        self.waiting = asyncio.Event()
        """Set when a ``sync`` call has read the server."""
        self._answering = asyncio.Event()
        self._answering.set()
        self.writes: list[str] = []
        """The name of every write method called."""
        self.write_failure: Exception | None = None
        """What every write raises."""
        self.meanwhile: list[Callable[[], object]] = []
        """What another client does just before each of the next calls to ``update``, one entry per call."""
        self.writing = asyncio.Event()
        """Set when a write has been applied."""
        self._accepting = asyncio.Event()
        self._accepting.set()
        self.lookups = 0
        """How often ``lists`` was called."""
        self.lookup_failure: Exception | None = None
        """What ``lists`` raises."""
        self.looking = asyncio.Event()
        """Set when a ``lists`` call has read the server."""
        self._listing = asyncio.Event()
        self._listing.set()
        self.loads: list[ListId] = []
        """The list of every ``load`` call."""
        self.loading = asyncio.Event()
        """Set when a ``load`` call has read the server."""
        self._loaded = asyncio.Event()
        self._loaded.set()

    def hold_lookup(self):
        """Keep the answers of ``lists`` calls back until ``release_lookup``."""
        self._listing.clear()
        self.looking.clear()

    def release_lookup(self):
        self._listing.set()

    def hold_loads(self):
        """Keep the answers of ``load`` calls back until ``release_loads``."""
        self._loaded.clear()
        self.loading.clear()

    def release_loads(self):
        self._loaded.set()

    async def lists(self) -> Sequence[TaskList]:
        self.lookups += 1
        if self.lookup_failure is not None:
            raise self.lookup_failure
        found = await super().lists()
        self.looking.set()
        _ = await self._listing.wait()
        return found

    def hold_writes(self):
        """Keep the answers of writes back until ``release_writes``."""
        self._accepting.clear()
        self.writing.clear()

    def release_writes(self):
        self._accepting.set()

    async def create(self, task: Task) -> Task:
        self._record_write('create')
        stored = await super().create(task)
        await self._answer_write()
        return stored

    async def update(self, task: Task) -> Task:
        self._record_write('update')
        if self.meanwhile:
            _ = self.meanwhile.pop(0)()
        stored = await super().update(task)
        await self._answer_write()
        return stored

    async def delete(self, task: Task):
        self._record_write('delete')
        await super().delete(task)
        await self._answer_write()

    def _record_write(self, name: str):
        self.writes.append(name)
        if self.write_failure is not None:
            raise self.write_failure

    async def _answer_write(self):
        self.writing.set()
        _ = await self._accepting.wait()

    def hold(self):
        """Keep the answers of ``sync`` calls back until ``release``."""
        self._answering.clear()
        self.waiting.clear()

    def release(self):
        self._answering.set()

    async def load(self, list_id: ListId) -> FullSync:
        self.loads.append(list_id)
        self._fail(list_id)
        result = await super().load(list_id)
        self.loading.set()
        _ = await self._loaded.wait()
        self.latest[list_id] = result.token
        return result

    async def sync(self, list_id: ListId, token: SyncToken) -> FullSync | DeltaSync:
        self.calls.append((list_id, token))
        self._fail(list_id)
        result = await super().sync(list_id, token)
        self.waiting.set()
        _ = await self._answering.wait()
        self.latest[list_id] = result.token
        return result

    def _fail(self, list_id: ListId):
        if list_id in self.failures:
            raise self.failures[list_id]
