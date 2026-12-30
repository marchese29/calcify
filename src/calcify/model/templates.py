"""Templates: what calcify makes tasks from (design doc section 5)."""

from dataclasses import dataclass
from datetime import date
from datetime import time as TimeOfDay
from enum import Enum, auto
from typing import Final, Literal

from calcify.model.duration import CalendarDuration
from calcify.model.tasks import Alarm, ListId, MemberId, TemplateId


class InvalidSchedule(ValueError):
    """The schedule can't give due dates. Raised when a schedule is constructed."""


@dataclass(frozen=True, slots=True)
class CalendarSchedule:
    """Due at the next point of a repeating calendar pattern."""

    pattern: str
    """The value of an RRULE, such as ``FREQ=WEEKLY;BYDAY=TU``."""
    starts: date
    """The first day the pattern may fall on."""
    time: TimeOfDay | None = None


@dataclass(frozen=True, slots=True)
class AfterCompletionSchedule:
    """Due this long after the previous instance was completed."""

    interval: CalendarDuration
    time: TimeOfDay | None = None


@dataclass(frozen=True, slots=True)
class NoSchedule:
    """No due date."""


type Schedule = CalendarSchedule | AfterCompletionSchedule | NoSchedule


@dataclass(frozen=True, slots=True)
class ScheduleDue:
    """Due per the created template's schedule."""


@dataclass(frozen=True, slots=True)
class OffsetDue:
    """Due this long after the completion."""

    offset: CalendarDuration


type DueRule = ScheduleDue | OffsetDue


@dataclass(frozen=True, slots=True)
class FixedAssignee:
    member: MemberId


@dataclass(frozen=True, slots=True)
class RotationAssignee:
    """The next member after the previous instance's assignee, in this order."""

    members: tuple[MemberId, ...]


@dataclass(frozen=True, slots=True)
class NoAssignee:
    """Nobody: anyone can claim the instance."""


type AssigneeRule = FixedAssignee | RotationAssignee | NoAssignee


class Keep(Enum):
    KEEP = auto()


KEEP: Final = Keep.KEEP
"""Leave the field as it is."""


@dataclass(frozen=True, slots=True)
class InstanceChanges:
    """The fields an update sets on open instances. ``None`` clears a field, and ``KEEP`` leaves it."""

    summary: str | Literal[Keep.KEEP] = KEEP
    description: str | Literal[Keep.KEEP] | None = KEEP
    priority: int | Literal[Keep.KEEP] = KEEP
    categories: tuple[str, ...] | Literal[Keep.KEEP] = KEEP
    alarm: Alarm | Literal[Keep.KEEP] | None = KEEP
    assignee: MemberId | Literal[Keep.KEEP] | None = KEEP


@dataclass(frozen=True, slots=True)
class CreateAction:
    """Creates an instance of a template, which can be the template that owns the action."""

    template_id: TemplateId
    due: DueRule
    list_id: ListId | None
    """``None`` means the created template's list."""
    assignee: AssigneeRule


@dataclass(frozen=True, slots=True)
class UpdateAction:
    """Changes the open instances of a template."""

    template_id: TemplateId
    changes: InstanceChanges


type Action = CreateAction | UpdateAction


@dataclass(frozen=True, slots=True)
class Template:
    id: TemplateId
    summary: str
    description: str | None
    priority: int
    categories: tuple[str, ...]
    alarm: Alarm | None
    list_id: ListId
    """The default list for instances."""
    schedule: Schedule
    on_completed: tuple[Action, ...]
    """Run in order when an instance is completed."""
    apply_edits_to_open_instances: bool
