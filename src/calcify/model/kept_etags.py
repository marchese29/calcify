"""Whether anybody has touched an instance since calcify made it (design doc section 6.7)."""

from calcify.model.tasks import ETag, ListId, Task, TaskUid


class KeptETags:
    """The ETag calcify last wrote on each instance it made after another one, in memory only."""

    def __init__(self):
        # by list too, so that a moved instance counts as touched even if its ETag stays
        self._etags: dict[tuple[ListId, TaskUid], ETag] = {}

    def keep(self, made: Task):
        """Keep the ETag of an instance as calcify has just created it."""
        self._etags[made.list_id, made.uid] = made.etag

    def move_on(self, written: Task, *, changed_from: ETag):
        """Note a write of calcify's own. The kept ETag moves on only if the task changed was at it."""
        key = written.list_id, written.uid
        if self._etags.get(key) == changed_from:
            self._etags[key] = written.etag

    def is_untouched(self, task: Task) -> bool:
        """Whether ``task`` is open and as calcify last wrote it."""
        return task.is_open and self._etags.get((task.list_id, task.uid)) == task.etag

    def forget(self, task: Task):
        _ = self._etags.pop((task.list_id, task.uid), None)
