"""The follow-ups calcify wrote, and whether anybody has touched them since (design doc section 6.7)."""

from collections.abc import Callable
from dataclasses import dataclass, replace

from calcify.model.ports import TaskWriter
from calcify.model.tasks import ETag, ListId, Task, TaskUid
from calcify.reactor.steps import Completion


@dataclass(frozen=True, slots=True)
class _Written:
    etag: ETag
    """The one calcify last wrote."""
    completion: Completion
    """What the follow-up was created for."""


class FollowUps:
    """Writes follow-ups, and keeps the ETag of each one it created, in memory only.

    Every write of calcify's own to an open instance goes through here, so that it does not count as a touch.
    """

    def __init__(self, writer: TaskWriter):
        self._writer = writer
        self._written: dict[tuple[ListId, TaskUid], _Written] = {}

    def completion_if_untouched(self, task: Task) -> Completion | None:
        """The completion ``task`` was created for, if it is open and as calcify last wrote it."""
        written = self._written.get((task.list_id, task.uid))
        if written is None or not task.is_open or task.etag != written.etag:
            return None
        return written.completion

    async def create(self, task: Task, completion: Completion):
        stored = await self._writer.create(task)
        # From what the writer returns: the copy may already have someone's edit.
        self._written[stored.list_id, stored.uid] = _Written(stored.etag, completion)

    async def change(self, list_id: ListId, uid: TaskUid, change: Callable[[Task], Task]):
        """``TaskWriter.change`` without an ETag. The kept one moves on only if the task changed was at it."""
        changed_from: ETag = ''

        def noting(task: Task) -> Task:
            nonlocal changed_from
            # a refused change is made again, so the last call is the one that was written
            changed_from = task.etag
            return change(task)

        stored = await self._writer.change(list_id, uid, noting, if_match=None)
        written = self._written.get((list_id, uid))
        if written is not None and written.etag == changed_from:
            self._written[list_id, uid] = replace(written, etag=stored.etag)

    async def delete(self, task: Task):
        await self._writer.delete(task.list_id, task.uid, if_match=task.etag)
        del self._written[task.list_id, task.uid]
