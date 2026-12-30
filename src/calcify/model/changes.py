"""What the local copy publishes. Changes describe every task, open or not, and the task lists."""

from dataclasses import dataclass

from calcify.model.tasks import Task, TaskList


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


@dataclass(frozen=True, slots=True)
class ListAdded:
    list: TaskList
    """A task list that appeared on the account."""


@dataclass(frozen=True, slots=True)
class ListUpdated:
    """A task list's name changed."""

    before: TaskList
    after: TaskList


@dataclass(frozen=True, slots=True)
class ListRemoved:
    list: TaskList
    """The list as last seen."""


type ListChange = ListAdded | ListUpdated | ListRemoved

type Change = TaskChange | ListChange
