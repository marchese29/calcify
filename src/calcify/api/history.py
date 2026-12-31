"""The chain of earlier instances behind a task (design doc 6.5)."""

from collections.abc import Iterable

from calcify.model.ports import NotFound
from calcify.model.tasks import ListId, Task, TaskUid


def earlier_instances(tasks: Iterable[Task], list_id: ListId, uid: TaskUid) -> list[Task]:
    """The finished tasks found by following ``prev_uid`` from the named task, newest first.

    A predecessor is taken from the list of the task that names it, or else is the first of ``tasks`` with its UID. An
    open one is left out, and the walk goes on past it. ``NotFound`` if the list doesn't hold the named task.
    """
    held: dict[tuple[ListId, TaskUid], Task] = {}
    first: dict[TaskUid, Task] = {}
    for task in tasks:
        held[task.list_id, task.uid] = task
        _ = first.setdefault(task.uid, task)

    if (task := held.get((list_id, uid))) is None:
        raise NotFound(f'there is no task {uid!r} in list {list_id!r}')
    # Another client can write a loop.
    visited = {(list_id, uid)}
    earlier: list[Task] = []
    while task.prev_uid is not None:
        previous = held.get((task.list_id, task.prev_uid)) or first.get(task.prev_uid)
        if previous is None or (previous.list_id, previous.uid) in visited:
            break
        visited.add((previous.list_id, previous.uid))
        if not previous.is_open:
            earlier.append(previous)
        task = previous
    return earlier
