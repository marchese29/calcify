"""What happened to a task, as far as the reactor cares."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from operator import itemgetter

from calcify.model.changes import TaskUpdated
from calcify.model.tasks import Task, TaskStatus, TemplateId


@dataclass(frozen=True, slots=True)
class Completed:
    """An instance of a template was completed."""

    instance: Task
    template_id: TemplateId


@dataclass(frozen=True, slots=True)
class Reopened:
    """A completed instance of a template is open again."""

    instance: Task
    template_id: TemplateId


def what_happened(change: TaskUpdated) -> Completed | Reopened | None:
    """The template and the one-time mark are those the task has after the change.

    A task that names no template is a one-off. Nothing happens to it, nor to a one-time instance.
    """
    before, after = change.before, change.after
    if after.template_id is None or after.one_time:
        return None
    if before.status != TaskStatus.COMPLETED:
        return Completed(after, after.template_id) if after.status == TaskStatus.COMPLETED else None
    return Reopened(after, after.template_id) if after.is_open else None


def completed_since(tasks: Iterable[Task], since: datetime) -> list[Completed]:
    """The instances found already completed, at or after ``since``, oldest completion first.

    One-time instances are left out.
    """
    found = [
        (task.completed, Completed(task, task.template_id))
        for task in tasks
        if task.template_id is not None
        and not task.one_time
        and task.status == TaskStatus.COMPLETED
        and task.completed is not None
        and task.completed >= since
    ]
    return [completed for _, completed in sorted(found, key=itemgetter(0))]
