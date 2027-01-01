"""What the local copy and the template database publish.

The local copy's changes describe every task, open or not, and the task lists, and say when a sync pass has ended.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from calcify.model.tasks import Task, TaskList
from calcify.model.templates import Template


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


class SyncCause(StrEnum):
    """Why a sync pass was asked for."""

    ANNOUNCEMENT = 'announcement'
    """The push stream announced a change."""
    STREAM_OPENED = 'stream-opened'
    """The push stream opened, so anything may have changed while it was closed."""
    POLL = 'poll'
    REFUSED_WRITE = 'refused-write'
    """A write was refused, and its maker needs the copy up to date."""


@dataclass(frozen=True, slots=True)
class SyncFinished:
    """A sync pass has ended. It follows every change of that pass."""

    began: datetime
    complete: bool
    """The lists were looked up and every one of them was synced."""
    cause: SyncCause


type Change = TaskChange | ListChange | SyncFinished


@dataclass(frozen=True, slots=True)
class TemplateAdded:
    template: Template


@dataclass(frozen=True, slots=True)
class TemplateUpdated:
    before: Template
    after: Template
    at: datetime
    """When the edit was saved, by the clock that gives a task its ``created``."""
    change_open_instances: bool
    """Whether the edit reaches the open instances too, as whoever made it said."""


@dataclass(frozen=True, slots=True)
class TemplateDeleted:
    template: Template
    """The template as last seen."""


@dataclass(frozen=True, slots=True)
class TemplateStarted:
    """calcify gave the template its first date. It is no edit, so it reaches no instance."""

    template: Template
    """As it now is."""


type TemplateChange = TemplateAdded | TemplateUpdated | TemplateDeleted | TemplateStarted
