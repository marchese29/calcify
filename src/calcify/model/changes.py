"""What the local copy publishes. Changes describe every task, open or not."""

from dataclasses import dataclass

from calcify.model.tasks import Task


@dataclass(frozen=True, slots=True)
class TaskAdded:
    task: Task


@dataclass(frozen=True, slots=True)
class TaskUpdated:
    before: Task
    after: Task


@dataclass(frozen=True, slots=True)
class TaskDeleted:
    task: Task
    """The task as last seen."""


type TaskChange = TaskAdded | TaskUpdated | TaskDeleted
