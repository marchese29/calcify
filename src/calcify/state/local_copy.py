"""Every task of every list, kept in step with the store."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

from calcify.model.changes import (
    Change,
    ListAdded,
    ListRemoved,
    ListUpdated,
    SyncCause,
    SyncFinished,
    TaskAdded,
    TaskChange,
    TaskDeleted,
    TaskUpdated,
)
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
from calcify.subscriber import Changes

_log = logging.getLogger(__name__)

MAX_PENDING_CHANGES = 1000

_ATTEMPTS = 3
"""How often a change without ``if_match`` is sent before its refusal is passed on."""


def _by_uid(tasks: Iterable[Task]) -> dict[TaskUid, Task]:
    return {task.uid: task for task in tasks}


@dataclass(frozen=True, slots=True)
class _ListTasks:
    """A list's tasks as of the store's latest result for it, and the writes accepted since."""

    tasks: Mapping[TaskUid, Task]
    token: SyncToken

    def after(self, result: FullSync | DeltaSync) -> '_ListTasks':
        match result:
            case FullSync():
                tasks = _by_uid(result.tasks)
            case DeltaSync():
                removed = set(result.removed)
                kept = {uid: task for uid, task in self.tasks.items() if uid not in removed}
                tasks = kept | _by_uid(result.upserted)
        return _ListTasks(tasks, result.token)


@dataclass(slots=True)
class _ListRecord:
    """What the copy keeps for one list."""

    task_list: TaskList
    held: _ListTasks
    # Held by a write, by a sync of the list and by its removal, so that no two overlap.
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


async def _load(store: WritableTaskStore, list_id: ListId) -> _ListTasks:
    full = await store.load(list_id)
    return _ListTasks(_by_uid(full.tasks), full.token)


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
    """The local copy, a ``TaskFeed``, a ``TaskReader``, a ``TaskWriter`` and a ``SyncRecord``.

    Get one from ``load_state``, so that it is never partly loaded.
    """

    def __init__(self, store: WritableTaskStore, held: Mapping[TaskList, _ListTasks], now: Callable[[], datetime]):
        self._store = store
        self._now = now
        self._records: dict[ListId, _ListRecord] = {
            task_list.id: _ListRecord(task_list, held_list) for task_list, held_list in held.items()
        }
        """The held lists, in the order subscribers are given them."""
        self._subscribers: set[Changes[Change]] = set()
        # Held for a whole pass of `sync`, so that only one at a time adds, removes or walks the lists.
        self._pass_lock = asyncio.Lock()
        self._passes = 0
        self._last_pass: SyncFinished | None = None

    @property
    def passes(self) -> int:
        return self._passes

    @property
    def last_pass(self) -> SyncFinished | None:
        return self._last_pass

    @property
    def last_pass_complete(self) -> bool:
        """Whether the last ``sync`` pass to end was complete. True after the load.

        A pass that raised was not complete. A cancelled pass leaves the value as it was.
        """
        return self._last_pass is None or self._last_pass.complete

    async def sync(self, cause: SyncCause = SyncCause.REFUSED_WRITE):
        """Look up the task lists, bring every list up to date, and publish what changed.

        A lookup that fails is logged and the lists are kept. A list the lookup no longer gives is removed. A new list
        is loaded, and left out until it can be. A list the store can't sync is logged and keeps what it had. A pass
        that is running is waited for, and so is a list that is being written. ``SyncFinished`` follows the changes of
        a pass, unless the pass raises or is cancelled. ``cause`` is why the pass was asked for; its default is that of
        ``TaskWriter.sync``.
        """
        async with self._pass_lock:
            began = self._now()
            try:
                added, complete = await self._follow_lists()
                for list_id, record in self._records.items():
                    if list_id not in added:
                        async with record.lock:
                            if not await self._sync_list_or_log(list_id):
                                complete = False
            except Exception:
                self._record_pass(SyncFinished(began, False, cause))
                raise
            finished = SyncFinished(began, complete, cause)
            self._record_pass(finished)
            self._publish((finished,))

    def _record_pass(self, ended: SyncFinished):
        self._passes += 1
        self._last_pass = ended

    async def create(self, task: Task) -> Task:
        """Store a new task. A ``Conflict`` is passed on without a sync: the next poll brings the task in."""
        async with self._locked(task.list_id):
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
        async with self._locked(list_id):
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
        async with self._locked(list_id):
            held = self._held_at(list_id, uid, if_match)
            if not held.is_open:
                raise WrongStatus(f'task {uid!r} is not open')
            async with self._synced_if_refused(list_id):
                await self._store.delete(held)
            self._apply(list_id, removed=(uid,))

    def tasks(self) -> tuple[Task, ...]:
        return tuple(task for record in self._records.values() for task in record.held.tasks.values())

    @asynccontextmanager
    async def subscribe(self) -> AsyncGenerator[Subscription]:
        # No `await` up to the `yield`, so the three parts are of one moment.
        changes = Changes[Change](MAX_PENDING_CHANGES)
        lists = tuple(record.task_list for record in self._records.values())
        open_tasks = tuple(task for task in self.tasks() if task.is_open)
        self._subscribers.add(changes)
        try:
            yield Subscription(lists, open_tasks, changes)
        finally:
            self._subscribers.remove(changes)
            changes.end()

    @asynccontextmanager
    async def _locked(self, list_id: ListId) -> AsyncGenerator[None]:
        """Take the lock of a list the copy holds. ``NotFound`` if it is not held once the lock is taken."""
        missing = f'there is no task list {list_id!r}'
        if (record := self._records.get(list_id)) is None:
            raise NotFound(missing)
        async with record.lock:
            # The list may have been removed during the wait.
            if self._records.get(list_id) is not record:
                raise NotFound(missing)
            yield

    def _held_task(self, list_id: ListId, uid: TaskUid) -> Task:
        if (task := self._records[list_id].held.tasks.get(uid)) is None:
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

    async def _follow_lists(self) -> tuple[set[ListId], bool]:
        """Publish removed lists, then renamed ones, then load and publish new ones.

        Returns the new ones, and whether the lookup and every load worked. The caller holds the pass lock.
        """
        try:
            found = await self._store.lists()
        except StoreError as error:
            _log.warning('could not look up the task lists: %s', error)
            return set(), False
        given = {task_list.id for task_list in found}
        for list_id in [list_id for list_id in self._records if list_id not in given]:
            await self._remove_list(list_id)
        renamed: list[Change] = []
        for task_list in found:
            if (record := self._records.get(task_list.id)) is not None and record.task_list != task_list:
                renamed.append(ListUpdated(record.task_list, task_list))
                record.task_list = task_list
        self._order_lists(found)
        self._publish(renamed)
        added: set[ListId] = set()
        all_loaded = True
        for task_list in found:
            if task_list.id in self._records:
                continue
            try:
                held = await _load(self._store, task_list.id)
            except StoreError as error:
                _log.warning('could not load list %r: %s', task_list.id, error)
                all_loaded = False
                continue
            # No `await` from here, so that a subscriber sees all of the new list or none of it.
            self._records[task_list.id] = _ListRecord(task_list, held)
            self._order_lists(found)
            self._publish((ListAdded(task_list), *_changes({}, held.tasks)))
            added.add(task_list.id)
        return added, all_loaded

    async def _remove_list(self, list_id: ListId):
        """Drop a list and publish its tasks as deleted, once no write holds it."""
        record = self._records[list_id]
        async with record.lock:
            # No `await` from here, so that a subscriber sees all of the list or none of it.
            del self._records[list_id]
            self._publish((*_changes(record.held.tasks, {}), ListRemoved(record.task_list)))

    def _order_lists(self, found: Sequence[TaskList]):
        """Order the held lists as the store gave them. Every held list must be among them."""
        self._records = {
            task_list.id: self._records[task_list.id] for task_list in found if task_list.id in self._records
        }

    async def _sync_list(self, list_id: ListId):
        """Sync one list and publish what changed. A ``StoreError`` propagates. The caller holds the list's lock."""
        held = self._records[list_id].held
        result = await self._store.sync(list_id, held.token)
        self._replace(list_id, held.after(result))

    async def _sync_list_or_log(self, list_id: ListId) -> bool:
        """``_sync_list``, but a list the store can't sync is logged and keeps what it had. False for such a list."""
        try:
            await self._sync_list(list_id)
        except StoreError as error:
            _log.warning('could not sync list %r: %s', list_id, error)
            return False
        return True

    @asynccontextmanager
    async def _synced_if_refused(self, list_id: ListId) -> AsyncGenerator[None]:
        """Sync the list if the store refuses the write, so that the stream carries the task as it now is."""
        try:
            yield
        except Conflict:
            _ = await self._sync_list_or_log(list_id)
            raise

    def _apply(self, list_id: ListId, *, upserted: tuple[Task, ...] = (), removed: tuple[TaskUid, ...] = ()):
        """Apply an accepted write to the copy and publish it. The list keeps its sync token."""
        held = self._records[list_id].held
        self._replace(list_id, held.after(DeltaSync(upserted, removed, held.token)))

    def _replace(self, list_id: ListId, held: _ListTasks):
        """Hold the new list and publish the difference. Not async, so that no subscriber sees one without the other."""
        record = self._records[list_id]
        changes = _changes(record.held.tasks, held.tasks)
        record.held = held
        self._publish(changes)

    def _publish(self, changes: Sequence[Change]):
        for subscriber in self._subscribers:
            for change in changes:
                subscriber.put(change)


def _utc_now() -> datetime:
    return datetime.now(UTC)


async def load_state(store: WritableTaskStore, *, now: Callable[[], datetime] = _utc_now) -> State:
    """Load every list. Raises ``StoreError`` if any of it can't be loaded.

    ``now`` is the clock that ``SyncFinished.began`` is read from.
    """
    held: dict[TaskList, _ListTasks] = {}
    for task_list in await store.lists():
        held[task_list] = await _load(store, task_list.id)
    return State(store, held, now)
