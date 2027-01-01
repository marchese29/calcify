"""An in-memory `WritableTaskStore`, which tests also drive as another client of the same server."""

import secrets
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace

from calcify.model.ports import Conflict, DeltaSync, FullSync, NotFound, StoreError, SyncToken
from calcify.model.tasks import ListId, Task, TaskList, TaskUid


@dataclass(frozen=True)
class _Snapshot:
    """What a token's holder knows: the list when the token was issued, plus what `create` has stored since."""

    list_id: ListId
    tasks: dict[TaskUid, Task]
    created: dict[TaskUid, None] = field(default_factory=dict)
    """What `create` has stored since, and `delete` has not removed. The token's holder knows of these too."""


class InMemoryTaskStore:
    def __init__(self, lists: Iterable[TaskList]):
        self.reachable = True
        self._lists: dict[ListId, TaskList] = {}
        self._tasks: dict[ListId, dict[TaskUid, Task]] = {}
        for task_list in lists:
            self.add_list(task_list)
        self._snapshots: dict[SyncToken, _Snapshot] = {}
        self._revision = 0

    async def lists(self) -> Sequence[TaskList]:
        self._check_reachable()
        return tuple(self._lists.values())

    async def load(self, list_id: ListId) -> FullSync:
        tasks = self._read(list_id)
        return FullSync(tuple(tasks.values()), self._issue_token(list_id, tasks))

    async def sync(self, list_id: ListId, token: SyncToken) -> FullSync | DeltaSync:
        tasks = self._read(list_id)
        before = self._snapshots.get(token)
        if before is None or before.list_id != list_id:
            return await self.load(list_id)
        return DeltaSync(
            upserted=tuple(task for uid, task in tasks.items() if before.tasks.get(uid) != task),
            removed=tuple(uid for uid in dict.fromkeys((*before.tasks, *before.created)) if uid not in tasks),
            token=self._issue_token(list_id, tasks),
        )

    async def create(self, task: Task) -> Task:
        if task.uid in self._writable(task.list_id):
            raise Conflict(f'task {task.uid!r} already exists')
        stored = self.put(task)
        for snapshot in self._snapshots_of(task.list_id):
            snapshot.created[task.uid] = None
        return stored

    async def update(self, task: Task) -> Task:
        self._check_held(task)
        return self.put(task)

    async def delete(self, task: Task):
        self._check_held(task)
        self.remove(task.list_id, task.uid)
        for snapshot in self._snapshots_of(task.list_id):
            _ = snapshot.created.pop(task.uid, None)

    def put(self, task: Task) -> Task:
        """Add or replace a task, as another client would. Returns it as stored, with its new ETag."""
        self._revision += 1
        stored = replace(task, etag=f'"{self._revision}"')
        self._tasks[stored.list_id][stored.uid] = stored
        return stored

    def remove(self, list_id: ListId, uid: TaskUid):
        """Delete a task, as another client would."""
        del self._tasks[list_id][uid]

    def move(self, task: Task, list_id: ListId):
        """Move a task to another list, as another client would on a server that keeps the ETag of unchanged text."""
        self.remove(task.list_id, task.uid)
        self._tasks[list_id][task.uid] = replace(task, list_id=list_id)

    def add_list(self, task_list: TaskList):
        """Make an empty list, as another client would."""
        self._lists[task_list.id] = task_list
        self._tasks[task_list.id] = {}

    def rename_list(self, list_id: ListId, name: str):
        """Rename a list, as another client would."""
        self._lists[list_id] = replace(self._lists[list_id], name=name)

    def remove_list(self, list_id: ListId):
        """Delete a list and its tasks, as another client would."""
        del self._lists[list_id]
        del self._tasks[list_id]

    def refuse_tokens(self):
        """Refuse every token issued so far."""
        self._snapshots.clear()

    def _check_reachable(self):
        if not self.reachable:
            raise StoreError('the store is unreachable')

    def _read(self, list_id: ListId) -> dict[TaskUid, Task]:
        self._check_reachable()
        if list_id not in self._tasks:
            raise StoreError(f'no task list {list_id!r}')
        return self._tasks[list_id]

    def _writable(self, list_id: ListId) -> dict[TaskUid, Task]:
        self._check_reachable()
        if list_id not in self._tasks:
            raise NotFound(f'no task list {list_id!r}')
        return self._tasks[list_id]

    def _check_held(self, task: Task):
        held = self._writable(task.list_id).get(task.uid)
        if held is None or held.etag != task.etag:
            raise Conflict(f'task {task.uid!r} is not at ETag {task.etag!r}')

    def _snapshots_of(self, list_id: ListId) -> Iterable[_Snapshot]:
        return (snapshot for snapshot in self._snapshots.values() if snapshot.list_id == list_id)

    def _issue_token(self, list_id: ListId, tasks: dict[TaskUid, Task]) -> SyncToken:
        token = secrets.token_hex(16)
        self._snapshots[token] = _Snapshot(list_id, dict(tasks))
        return token
