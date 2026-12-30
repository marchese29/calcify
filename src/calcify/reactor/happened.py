"""What happened to a task, as far as the reactor cares."""

from dataclasses import dataclass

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
    """The template is the one the task names after the change: a task that names none is a one-off."""
    before, after = change.before, change.after
    if after.template_id is None:
        return None
    if before.status != TaskStatus.COMPLETED:
        return Completed(after, after.template_id) if after.status == TaskStatus.COMPLETED else None
    return Reopened(after, after.template_id) if after.is_open else None
