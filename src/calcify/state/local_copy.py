"""Every task of every list, kept in step with the store."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Iterable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass

from calcify.model.changes import TaskAdded, TaskChange, TaskDeleted, TaskUpdated
from calcify.model.ports import DeltaSync, FullSync, StoreError, Subscription, SyncToken, TaskStore
from calcify.model.tasks import ListId, Task, TaskList, TaskUid
from calcify.state.subscriber import Changes

_log = logging.getLogger(__name__)


def _by_uid(tasks: Iterable[Task]) -> dict[TaskUid, Task]:
    return {task.uid: task for task in tasks}


@dataclass(frozen=True, slots=True)
class _HeldList:
    """A list as of the store's latest result for it."""

    tasks: Mapping[TaskUid, Task]
    token: SyncToken

    def after(self, result: FullSync | DeltaSync) -> '_HeldList':
        match result:
            case FullSync():
                tasks = _by_uid(result.tasks)
            case DeltaSync():
                removed = set(result.removed)
                kept = {uid: task for uid, task in self.tasks.items() if uid not in removed}
                tasks = kept | _by_uid(result.upserted)
        return _HeldList(tasks, result.token)


def _changes(before: Mapping[TaskUid, Task], after: Mapping[TaskUid, Task]) -> list[TaskChange]:
    """What happened to a list's tasks, deletions first."""
    changes: list[TaskChange] = [TaskDeleted(task) for uid, task in before.items() if uid not in after]
    for uid, task in after.items():
        if uid not in before:
            changes.append(TaskAdded(task))
        elif before[uid] != task:
            changes.append(TaskUpdated(before[uid], task))
    return changes


class State:
    """The local copy, a ``TaskFeed``. Get one from ``load_state``, so that it is never partly loaded."""

    def __init__(self, store: TaskStore, held: Mapping[TaskList, _HeldList]):
        self._store = store
        self._lists = tuple(held)
        self._held: dict[ListId, _HeldList] = {task_list.id: held_list for task_list, held_list in held.items()}
        self._subscribers: set[Changes] = set()
        self._syncing = asyncio.Lock()

    async def sync(self):
        """Bring every list up to date, and publish what changed.

        A list the store can't sync is logged and keeps what it had. A call made while another runs waits, then syncs.
        """
        async with self._syncing:
            for list_id, held in self._held.items():
                try:
                    result = await self._store.sync(list_id, held.token)
                except StoreError as error:
                    _log.warning('could not sync list %r: %s', list_id, error)
                    continue
                self._replace(list_id, held.after(result))

    @asynccontextmanager
    async def subscribe(self) -> AsyncGenerator[Subscription]:
        # No `await` up to the `yield`, so the three parts are of one moment.
        changes = Changes()
        open_tasks = tuple(task for held in self._held.values() for task in held.tasks.values() if task.is_open)
        self._subscribers.add(changes)
        try:
            yield Subscription(self._lists, open_tasks, changes)
        finally:
            self._subscribers.remove(changes)
            changes.end()

    def _replace(self, list_id: ListId, held: _HeldList):
        """Hold the new list and publish the difference. Not async, so that no subscriber sees one without the other."""
        changes = _changes(self._held[list_id].tasks, held.tasks)
        self._held[list_id] = held
        for subscriber in self._subscribers:
            for change in changes:
                subscriber.put(change)


async def load_state(store: TaskStore) -> State:
    """Load every list. Raises ``StoreError`` if any of it can't be loaded."""
    held: dict[TaskList, _HeldList] = {}
    for task_list in await store.lists():
        full = await store.load(task_list.id)
        held[task_list] = _HeldList(_by_uid(full.tasks), full.token)
    return State(store, held)
