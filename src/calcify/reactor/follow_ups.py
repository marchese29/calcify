"""The follow-ups calcify wrote, and whether anybody has touched them since (design doc section 6.7)."""

from collections.abc import Callable

from calcify.model.kept_etags import KeptETags
from calcify.model.ports import TaskWriter
from calcify.model.tasks import ETag, ListId, Task, TaskUid
from calcify.reactor.steps import Completion


class FollowUps:
    """Writes follow-ups, and keeps which completion each one it created was for, in memory only.

    Every write of calcify's own to an open instance goes through here, so that it does not count as a touch.
    """

    def __init__(self, writer: TaskWriter, kept_etags: KeptETags):
        self._writer = writer
        self._kept_etags = kept_etags
        self._completions: dict[tuple[ListId, TaskUid], Completion] = {}

    def completion_if_untouched(self, task: Task) -> Completion | None:
        """The completion ``task`` was created for, if it is open and as calcify last wrote it."""
        if not self._kept_etags.is_untouched(task):
            return None
        return self._completions.get((task.list_id, task.uid))

    async def create(self, task: Task, completion: Completion):
        stored = await self._writer.create(task)
        # From what the writer returns: the copy may already have someone's edit.
        self._kept_etags.keep(stored)
        self._completions[stored.list_id, stored.uid] = completion

    async def change(self, list_id: ListId, uid: TaskUid, change: Callable[[Task], Task]):
        """``TaskWriter.change`` without an ETag. The kept one moves on only if the task changed was at it."""
        changed_from: ETag = ''

        def noting(task: Task) -> Task:
            nonlocal changed_from
            # a refused change is made again, so the last call is the one that was written
            changed_from = task.etag
            return change(task)

        stored = await self._writer.change(list_id, uid, noting, if_match=None)
        self._kept_etags.move_on(stored, changed_from=changed_from)

    async def delete(self, task: Task):
        await self._writer.delete(task.list_id, task.uid, if_match=task.etag)
        self._kept_etags.forget(task)
        del self._completions[task.list_id, task.uid]
