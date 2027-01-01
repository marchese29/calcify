"""Finished tasks: the chain behind a task, and the tasks finished since a time (design doc 6.5 and 7.3)."""

from collections.abc import Iterable
from datetime import datetime, timedelta

from calcify.model.ports import NotFound
from calcify.model.tasks import UTC_EPOCH, ListId, Task, TaskUid, TemplateId


def finished_since(tasks: Iterable[Task], since: datetime, template_id: TemplateId | None) -> list[Task]:
    """The tasks that finished at ``since`` or later, newest first, only those of ``template_id`` unless it is ``None``.

    Tasks that finished at the same time go by ``created``, the later first and those without one last, then by UID
    and list id.
    """
    # times are compared as instants: `<` can't tell the two passes of a repeated hour apart in one zone
    earliest = since - UTC_EPOCH
    found = [
        (at - UTC_EPOCH, task)
        for task in tasks
        if (at := task.finished_at) is not None
        and at - UTC_EPOCH >= earliest
        and (template_id is None or task.template_id == template_id)
    ]
    # Sorting is stable, so this order stays among those the second sort ties.
    found.sort(key=lambda each: (each[1].uid, each[1].list_id))
    found.sort(key=lambda each: (each[0], _age_rank(each[1].created)), reverse=True)
    return [task for _, task in found]


def _age_rank(created: datetime | None) -> tuple[bool, timedelta]:
    """Greater for a later ``created``, and least without one."""
    return (False, timedelta()) if created is None else (True, created - UTC_EPOCH)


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
