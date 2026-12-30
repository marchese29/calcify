"""Every task of every list, kept in step with the store."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace

from calcify.model.changes import Change, ListAdded, ListUpdated, TaskAdded, TaskChange, TaskDeleted, TaskUpdated
from calcify.model.ports import (
    Conflict,
    DeltaSync,
    FullSync,
    NotFound,
    StoreError,
    Subscription,
    SyncToken,
    WritableTaskStore,
    WrongStatus,
)
from calcify.model.tasks import ETag, ListId, Task, TaskList, TaskUid
from calcify.state.subscriber import Changes

_log = logging.getLogger(__name__)

_ATTEMPTS = 3
"""How often a change without ``if_match`` is sent before its refusal is passed on."""


def _by_uid(tasks: Iterable[Task]) -> dict[TaskUid, Task]:
    return {task.uid: task for task in tasks}


@dataclass(frozen=True, slots=True)
class _HeldList:
    """A list as of the store's latest result for it, and the writes accepted since."""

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


async def _load(store: WritableTaskStore, list_id: ListId) -> _HeldList:
    full = await store.load(list_id)
    return _HeldList(_by_uid(full.tasks), full.token)


def _changes(before: Mapping[TaskUid, Task], after: Mapping[TaskUid, Task]) -> list[TaskChange]:
    """What happened to a list's tasks, deletions first."""
    changes: list[TaskChange] = [TaskDeleted(task) for uid, task in before.items() if uid not in after]
    for uid, task in after.items():
        if uid not in before:
            changes.append(TaskAdded(task))
        elif before[uid] != task:
            changes.append(TaskUpdated(before[uid], task))
    return changes


def _changed(held: Task, change: Callable[[Task], Task]) -> Task:
    """What ``change`` makes of the held task, at the held ETag."""
    changed = change(held)
    if (changed.list_id, changed.uid) != (held.list_id, held.uid):
        raise ValueError(f'a change to task {held.uid!r} gave task {changed.uid!r} of list {changed.list_id!r}')
    return replace(changed, etag=held.etag)


class State:
    """The local copy, a ``TaskFeed`` and a ``TaskWriter``.

    Get one from ``load_state``, so that it is never partly loaded.
    """

    def __init__(self, store: WritableTaskStore, held: Mapping[TaskList, _HeldList]):
        self._store = store
        self._lists: dict[ListId, TaskList] = {task_list.id: task_list for task_list in held}
        """The held lists, in the order subscribers are given them."""
        self._held: dict[ListId, _HeldList] = {task_list.id: held_list for task_list, held_list in held.items()}
        self._subscribers: set[Changes] = set()
        # Held by a write and by a sync of the list, so that the two never overlap.
        self._locks: dict[ListId, asyncio.Lock] = {list_id: asyncio.Lock() for list_id in self._held}
        # Held for a whole pass of `sync`, so that only one at a time adds lists or walks them.
        self._pass_lock = asyncio.Lock()

    async def sync(self):
        """Look up the task lists, bring every list up to date, and publish what changed.

        A lookup that fails is logged and the lists are kept. A new list is loaded, and left out until it can be. A list
        the store can't sync is logged and keeps what it had. A pass that is running is waited for, and so is a list
        that is being written.
        """
        async with self._pass_lock:
            added = await self._follow_lists()
            for list_id, lock in self._locks.items():
                if list_id not in added:
                    async with lock:
                        await self._sync_list_or_log(list_id)

    async def create(self, task: Task) -> Task:
        """Store a new task. A ``Conflict`` is passed on without a sync: the next poll brings the task in."""
        async with self._lock(task.list_id):
            stored = await self._store.create(task)
            self._apply(task.list_id, upserted=(stored,))
            return stored

    async def change(
        self, list_id: ListId, uid: TaskUid, change: Callable[[Task], Task], *, if_match: ETag | None
    ) -> Task:
        """Write what ``change`` makes of the task, if the copy holds it at ``if_match``.

        With ``if_match=None``, which is for calcify's own changes, the ETag is not checked and a refused change is made
        again to the task as it now is, so ``change`` may be called more than once. The list is synced after each
        refusal: the third refusal is a ``Conflict``, a task that is gone after a sync is ``NotFound``, and a sync that
        fails raises its ``StoreError``.
        """
        async with self._lock(list_id):
            if if_match is None:
                return await self._reapply(list_id, uid, change)
            held = self._held_at(list_id, uid, if_match)
            changed = _changed(held, change)
            if changed == held:
                return held
            async with self._synced_if_refused(list_id):
                stored = await self._store.update(changed)
            self._apply(list_id, upserted=(stored,))
            return stored

    async def delete(self, list_id: ListId, uid: TaskUid, *, if_match: ETag):
        """Delete the task, if the copy holds it at ``if_match`` and it is open."""
        async with self._lock(list_id):
            held = self._held_at(list_id, uid, if_match)
            if not held.is_open:
                raise WrongStatus(f'task {uid!r} is not open')
            async with self._synced_if_refused(list_id):
                await self._store.delete(held)
            self._apply(list_id, removed=(uid,))

    @asynccontextmanager
    async def subscribe(self) -> AsyncGenerator[Subscription]:
        # No `await` up to the `yield`, so the three parts are of one moment.
        changes = Changes()
        open_tasks = tuple(task for held in self._held.values() for task in held.tasks.values() if task.is_open)
        self._subscribers.add(changes)
        try:
            yield Subscription(tuple(self._lists.values()), open_tasks, changes)
        finally:
            self._subscribers.remove(changes)
            changes.end()

    def _lock(self, list_id: ListId) -> asyncio.Lock:
        """The lock of a list the copy holds."""
        if (lock := self._locks.get(list_id)) is None:
            raise NotFound(f'there is no task list {list_id!r}')
        return lock

    def _held_task(self, list_id: ListId, uid: TaskUid) -> Task:
        if (task := self._held[list_id].tasks.get(uid)) is None:
            raise NotFound(f'there is no task {uid!r} in list {list_id!r}')
        return task

    def _held_at(self, list_id: ListId, uid: TaskUid, etag: ETag) -> Task:
        """The held task, which a write was made against at ``etag``."""
        task = self._held_task(list_id, uid)
        if task.etag != etag:
            raise Conflict(f'task {uid!r} is not at ETag {etag!r}')
        return task

    async def _reapply(self, list_id: ListId, uid: TaskUid, change: Callable[[Task], Task]) -> Task:
        """Change the task as held, and again after each refusal and sync. The caller holds the list's lock."""
        held = self._held_task(list_id, uid)
        for _ in range(_ATTEMPTS):
            changed = _changed(held, change)
            if changed == held:
                return held
            try:
                stored = await self._store.update(changed)
            except Conflict:
                await self._sync_list(list_id)
                held = self._held_task(list_id, uid)
            else:
                self._apply(list_id, upserted=(stored,))
                return stored
        raise Conflict(f'task {uid!r} was refused {_ATTEMPTS} times')

    async def _follow_lists(self) -> set[ListId]:
        """Publish renamed lists, then load and publish new ones, and return the new ones.

        The caller holds the pass lock. A list the store no longer gives stays held.
        """
        try:
            found = await self._store.lists()
        except StoreError as error:
            _log.warning('could not look up the task lists: %s', error)
            return set()
        renamed: list[Change] = []
        for task_list in found:
            if (before := self._lists.get(task_list.id)) is not None and before != task_list:
                self._lists[task_list.id] = task_list
                renamed.append(ListUpdated(before, task_list))
        self._order_lists(found)
        self._publish(renamed)
        added: set[ListId] = set()
        for task_list in found:
            if task_list.id in self._lists:
                continue
            try:
                held = await _load(self._store, task_list.id)
            except StoreError as error:
                _log.warning('could not load list %r: %s', task_list.id, error)
                continue
            # No `await` from here, so that a subscriber sees all of the new list or none of it.
            self._lists[task_list.id] = task_list
            self._order_lists(found)
            self._held[task_list.id] = held
            self._locks[task_list.id] = asyncio.Lock()
            self._publish((ListAdded(task_list), *_changes({}, held.tasks)))
            added.add(task_list.id)
        return added

    def _order_lists(self, found: Sequence[TaskList]):
        """Order the held lists as the store gave them, with those it did not give last."""
        given = [task_list.id for task_list in found if task_list.id in self._lists]
        # A dict keeps the first place of a repeated key, so this appends only the lists that were not given.
        self._lists = {list_id: self._lists[list_id] for list_id in (*given, *self._lists)}

    async def _sync_list(self, list_id: ListId):
        """Sync one list and publish what changed. A ``StoreError`` propagates. The caller holds the list's lock."""
        held = self._held[list_id]
        result = await self._store.sync(list_id, held.token)
        self._replace(list_id, held.after(result))

    async def _sync_list_or_log(self, list_id: ListId):
        """``_sync_list``, but a list the store can't sync is logged and keeps what it had."""
        try:
            await self._sync_list(list_id)
        except StoreError as error:
            _log.warning('could not sync list %r: %s', list_id, error)

    @asynccontextmanager
    async def _synced_if_refused(self, list_id: ListId) -> AsyncGenerator[None]:
        """Sync the list if the store refuses the write, so that the stream carries the task as it now is."""
        try:
            yield
        except Conflict:
            await self._sync_list_or_log(list_id)
            raise

    def _apply(self, list_id: ListId, *, upserted: tuple[Task, ...] = (), removed: tuple[TaskUid, ...] = ()):
        """Apply an accepted write to the copy and publish it. The list keeps its sync token."""
        held = self._held[list_id]
        self._replace(list_id, held.after(DeltaSync(upserted, removed, held.token)))

    def _replace(self, list_id: ListId, held: _HeldList):
        """Hold the new list and publish the difference. Not async, so that no subscriber sees one without the other."""
        changes = _changes(self._held[list_id].tasks, held.tasks)
        self._held[list_id] = held
        self._publish(changes)

    def _publish(self, changes: Sequence[Change]):
        for subscriber in self._subscribers:
            for change in changes:
                subscriber.put(change)


async def load_state(store: WritableTaskStore) -> State:
    """Load every list. Raises ``StoreError`` if any of it can't be loaded."""
    held: dict[TaskList, _HeldList] = {}
    for task_list in await store.lists():
        held[task_list] = await _load(store, task_list.id)
    return State(store, held)
