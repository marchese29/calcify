"""Templates: what calcify makes tasks from (design doc section 5)."""

from dataclasses import dataclass
from datetime import date
from datetime import time as TimeOfDay
from enum import Enum, auto
from typing import Final, Literal

from calcify.model.duration import CalendarDuration, Months
from calcify.model.pattern import WeekendRule, check_pattern
from calcify.model.tasks import Alarm, ListId, MemberId, TemplateId

_DAY = 86400
_LONGEST_INTERVAL = 36525 * _DAY
"""About a century: a longer interval could pass the year 9999."""


class InvalidSchedule(ValueError):
    """The schedule or due rule can't give due dates. Raised when one is constructed."""


@dataclass(frozen=True, slots=True)
class CalendarSchedule:
    """The schedule date is the next point of a repeating calendar pattern, as the weekend rule moves it."""

    pattern: str
    """The value of an RRULE, such as ``FREQ=WEEKLY;BYDAY=TU``."""
    starts: date | None
    """The first day the pattern may fall on. ``None`` until the chore is first made, which sets it."""
    time: TimeOfDay | None = None
    weekend: WeekendRule = WeekendRule.KEEP
    """Moves a point that falls on a weekend, which can be to a day before ``starts``."""

    def __post_init__(self):
        try:
            check_pattern(self.pattern, self.starts)
        except ValueError as error:
            raise InvalidSchedule(str(error)) from error


@dataclass(frozen=True, slots=True)
class AfterCompletionSchedule:
    """The schedule date is this long after the previous instance was completed."""

    interval: CalendarDuration | Months
    time: TimeOfDay | None = None

    def __post_init__(self):
        if isinstance(self.interval, Months):  # in range as constructed, and whole days
            return
        # both parts have one sign, so the sum has it too
        if not 0 < self.interval.days * _DAY + self.interval.seconds <= _LONGEST_INTERVAL:
            raise InvalidSchedule('the interval must be more than zero and at most 36525 days')
        if self.time is not None and self.interval.seconds:
            raise InvalidSchedule('an interval that is not whole days takes no time of day')


@dataclass(frozen=True, slots=True)
class NoSchedule:
    """The schedule date is the day the instance is made."""


type Schedule = CalendarSchedule | AfterCompletionSchedule | NoSchedule


@dataclass(frozen=True, slots=True)
class SameDay:
    """Due on the schedule date."""


@dataclass(frozen=True, slots=True)
class DueWindow:
    """Due this long after the schedule date."""

    length: CalendarDuration

    def __post_init__(self):
        if self.length.seconds or not 0 < self.length.days * _DAY <= _LONGEST_INTERVAL:
            raise InvalidSchedule('the due window must be whole days, more than zero and at most 36525 days')


@dataclass(frozen=True, slots=True)
class NoDeadline:
    """No due date."""


type DueRule = SameDay | DueWindow | NoDeadline
"""A template's due rule: how its due date follows from its schedule date."""


@dataclass(frozen=True, slots=True)
class ScheduleDue:
    """Due per the created template's schedule and due rule."""


@dataclass(frozen=True, slots=True)
class OffsetDue:
    """Due this long after the completion."""

    offset: CalendarDuration


type ActionDue = ScheduleDue | OffsetDue
"""When the instance a Create action makes is due."""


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
    due: ActionDue
    list_id: ListId | None
    """``None`` means the created template's list."""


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
    due_rule: DueRule
    assignee: AssigneeRule
    """Who a new instance goes to."""
    on_completed: tuple[Action, ...]
    """Run in order when an instance is completed."""
    apply_edits_to_open_instances: bool
