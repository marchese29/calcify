"""Tasks, task lists and members."""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

from calcify.model.duration import CalendarDuration

type MemberId = str
"""Stable id of a household member, e.g. ``dan``. Minted once, at first sign-in, and never changed.

It matches ``[a-z0-9-]+``, which keeps it safe as a property value.
"""

type ListId = str
"""Id of a CalDAV task list: the last path segment of its collection URL, URL-decoded.

It is stable when the list is renamed, and it is what ``exclude_lists`` names.
"""

type TaskUid = str
"""The task's iCalendar UID. A task is identified by its list and its UID."""

type TemplateId = str
"""Id of a template in calcify's database."""

type ETag = str
"""The CalDAV ETag of a task, exactly what the server sent, quotes included. Sent back as ``If-Match`` on writes."""

type DueDate = date | datetime
"""A day, or a time that always carries a timezone: no model object ever holds a naive datetime.

A time another client wrote with no usable timezone is read in the configured ``timezone``.
Never use this in a wire shape, where it would let the API accept times without a timezone.
"""


UTC_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
"""A time minus this compares by instant: in the repeated hour, and for a time with no UTC form."""


def at_midnight(value: DueDate, timezone: ZoneInfo) -> datetime:
    """``value`` as a time, a day meaning its midnight in ``timezone``."""
    return value if isinstance(value, datetime) else datetime.combine(value, time(), timezone)


def age_rank(created: datetime | None) -> tuple[bool, timedelta]:
    """Greater for a later ``created``, and least without one."""
    return (False, timedelta()) if created is None else (True, created - UTC_EPOCH)


def start_refusal(start: DueDate, due: DueDate, timezone: ZoneInfo) -> str | None:
    """Why ``start`` can't stand beside ``due``, or ``None`` if it can.

    ``timezone`` is the household's.
    """
    if isinstance(due, datetime) != isinstance(start, datetime):
        return 'one of due and start is a day and the other a time'
    # not `<`, which can't tell the two passes of a repeated hour apart in one zone
    if at_midnight(due, timezone) - UTC_EPOCH < at_midnight(start, timezone) - UTC_EPOCH:
        return 'due is before start'
    return None


class TaskStatus(StrEnum):
    """iCalendar ``STATUS``. ``CANCELLED`` is how calcify records a skipped instance."""

    NEEDS_ACTION = 'NEEDS-ACTION'
    COMPLETED = 'COMPLETED'
    CANCELLED = 'CANCELLED'


class TaskRemovedReason(StrEnum):
    COMPLETED = 'completed'
    SKIPPED = 'skipped'
    DELETED = 'deleted'


class TaskState(StrEnum):
    """Where an open task stands. No state is simply to do."""

    IN_PROGRESS = 'in-progress'
    BLOCKED = 'blocked'


@dataclass(frozen=True, slots=True)
class Alarm:
    """A ``VALARM``: when phones notify, relative to the task's due date.

    An alarm that can't be expressed as an offset before the due date reads as no alarm, and stays untouched in the
    VTODO.
    """

    before_due: CalendarDuration


@dataclass(frozen=True, slots=True)
class Task:
    """An open or finished task: native fields plus calcify's ``X-CALCIFY-*`` properties.

    A missing ``STATUS`` reads as open, unless the VTODO has ``COMPLETED``, which makes it completed.
    ``IN-PROCESS`` reads as open.
    """

    list_id: ListId
    uid: TaskUid
    etag: ETag
    summary: str
    description: str | None = None
    due: DueDate | None = None
    start: DueDate | None = None
    status: TaskStatus = TaskStatus.NEEDS_ACTION
    completed: datetime | None = None
    priority: int = 0
    """iCalendar ``PRIORITY``: 0 is undefined, 1 is highest, 9 is lowest."""
    categories: tuple[str, ...] = ()
    alarm: Alarm | None = None
    template_id: TemplateId | None = None
    """``X-CALCIFY-TEMPLATE``. ``None`` means a one-off task."""
    prev_uid: TaskUid | None = None
    """``X-CALCIFY-PREV``: the instance whose action created this one."""
    assignee: MemberId | None = None
    """``X-CALCIFY-ASSIGNEE``. ``None`` means unassigned, open to anyone to claim."""
    state: TaskState | None = None
    """``X-CALCIFY-STATE`` as held, whatever the status. It counts only while the task is open."""
    blocked_reason: str | None = None
    """The first ``COMMENT``, and only while ``state`` is blocked."""
    one_time: bool = False
    """``X-CALCIFY-ONE-TIME``: an instance outside its template's chain."""
    # Read-only: what a caller puts here is ignored. `create` writes CREATED; `update` never changes it.
    # Left out of `==`, or no written task would equal the one asked for. The ETag still shows the change.
    created: datetime | None = field(default=None, compare=False)
    """``CREATED``."""
    modified: datetime | None = field(default=None, compare=False)
    """``LAST-MODIFIED``, or else ``DTSTAMP``."""

    @property
    def is_open(self) -> bool:
        return self.status == TaskStatus.NEEDS_ACTION

    @property
    def finished_at(self) -> datetime | None:
        """``completed`` for a completed task that has it, else ``modified``. ``None`` for an open one."""
        if self.is_open:
            return None
        if self.status == TaskStatus.COMPLETED and self.completed is not None:
            return self.completed
        return self.modified


@dataclass(frozen=True, slots=True)
class TaskList:
    id: ListId
    name: str


@dataclass(frozen=True, slots=True)
class Member:
    id: MemberId
    name: str
