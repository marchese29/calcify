"""What the tests of the local copy share."""

import asyncio
from collections.abc import Sequence

from calcify.model.changes import TaskChange
from calcify.model.ports import DeltaSync, FullSync, Subscription, SyncToken
from calcify.model.tasks import ListId, Task, TaskList, TaskStatus
from tests.support.task_store import InMemoryTaskStore

CHORES = TaskList('chores', 'Chores')
ERRANDS = TaskList('errands', 'Errands')


def task(uid: str, list_id: ListId = CHORES.id, status: TaskStatus = TaskStatus.NEEDS_ACTION) -> Task:
    return Task(list_id=list_id, uid=uid, etag='', summary=f'Task {uid}', status=status)


async def pending(subscription: Subscription) -> list[TaskChange]:
    """The changes that are ready to be read."""
    changes: list[TaskChange] = []
    try:
        while True:
            async with asyncio.timeout(0.01):
                changes.append(await anext(subscription.changes))
    except TimeoutError:
        return changes


class WatchedStore(InMemoryTaskStore):
    """Records what ``sync`` is asked, can hold its answers back, and can fail one list."""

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

    def hold(self):
        """Keep the answers of ``sync`` calls back until ``release``."""
        self._answering.clear()
        self.waiting.clear()

    def release(self):
        self._answering.set()

    async def load(self, list_id: ListId) -> FullSync:
        self._fail(list_id)
        result = await super().load(list_id)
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
