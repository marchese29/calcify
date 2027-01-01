"""Request and response bodies for the HTTP API (design doc section 7).

These are wire shapes only. They mirror the design doc's data model (sections 4 and 5) closely, but the server's
own domain objects live in ``calcify.model`` and are converted at the API boundary.
"""

import re
import unicodedata
from datetime import date, datetime
from datetime import time as clock_time
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field, model_serializer
from pydantic import PlainSerializer, PlainValidator, SerializerFunctionWrapHandler, WithJsonSchema

from calcify.model.changes import SyncCause
from calcify.model.duration import CalendarDuration, Months, parse_interval
from calcify.model.pattern import START_YEARS
from calcify.model.tasks import ETag, ListId, MemberId, TaskRemovedReason, TaskState, TaskStatus, TaskUid, TemplateId
from calcify.model.templates import WeekendRule


def _whole_seconds(value: datetime) -> datetime:
    return value.replace(microsecond=0)


def _duration(value: object) -> CalendarDuration:
    match value:
        case CalendarDuration():  # from a model object
            return value
        case str():
            return CalendarDuration.parse(value)
        case _:
            raise ValueError('not an ISO 8601 duration string')


def _interval(value: object) -> CalendarDuration | Months:
    match value:
        case CalendarDuration() | Months():  # from a model object
            return value
        case str():
            return parse_interval(value)
        case _:
            raise ValueError('not an ISO 8601 duration string')


type Time = Annotated[AwareDatetime, AfterValidator(_whole_seconds)]
"""A time with its timezone. A fraction of a second is dropped."""

type DueDate = Time | date
"""A day by default. A time is optional and always carries a timezone."""

type Duration = Annotated[
    CalendarDuration,
    PlainValidator(_duration),
    PlainSerializer(str),
    WithJsonSchema({'type': 'string', 'format': 'duration'}),
]
"""An ISO 8601 duration string such as ``P1DT2H``: the days are calendar days and the time is exact."""

type Interval = Annotated[
    CalendarDuration | Months,
    PlainValidator(_interval),
    PlainSerializer(str),
    WithJsonSchema({'type': 'string', 'format': 'duration'}),
]
"""A ``Duration``, or whole calendar months on their own, such as ``P3M``."""

_HH_MM = re.compile(r'([01]\d|2[0-3]):[0-5]\d(:[0-5]\d)?', re.ASCII)


def _time_of_day(value: object) -> object:
    match value:
        case clock_time(tzinfo=None, microsecond=0):  # from a model object
            return value
        case str() if _HH_MM.fullmatch(value):
            return value
        case _:
            raise ValueError('not a time as HH:MM or HH:MM:SS')


# `format: time`, which Pydantic would publish, means a time with an offset.
type TimeOfDay = Annotated[clock_time, BeforeValidator(_time_of_day), WithJsonSchema({'type': 'string'})]
"""A time on the household's clock, so without an offset."""

type Priority = Annotated[int, Field(ge=0, le=9)]
"""iCalendar ``PRIORITY``: 0 is undefined, 1 is highest, 9 is lowest."""

Summary = Annotated[str, Field(pattern=r'\S')]
"""A task's title as a request gives it, with something in it besides whitespace. It is stored as sent."""
# Not a `type` statement, which would publish a reference in place of a string in the JSON schema.


def _one_line(text: str) -> str:
    # Cc is the control characters, Zl and Zp are U+2028 and U+2029.
    if any(unicodedata.category(char) in ('Cc', 'Zl', 'Zp') for char in text):
        raise ValueError('holds a line break or another control character')
    return text


type BlockedReason = Annotated[str, Field(pattern=r'\S'), AfterValidator(_one_line)]
"""Why a task is blocked, as a request gives it: one line, not only whitespace. It is stored as sent."""


class Schema(BaseModel):
    """Base for every API body: unknown fields are rejected rather than silently dropped."""

    model_config = ConfigDict(extra='forbid')


# --- Members and lists -------------------------------------------------------------------------------------------


class Member(Schema):
    id: MemberId
    name: str


class Me(Member):
    """The signed-in member, as ``GET /api/me`` gives them."""

    admin: bool


class MemberPatch(Schema):
    """Body of ``PATCH /api/members/{id}``."""

    name: Annotated[str, Field(min_length=1)]


class TaskList(Schema):
    id: ListId
    name: str


# --- Tasks -------------------------------------------------------------------------------------------------------


class Alarm(Schema):
    """A ``VALARM``: when phones notify, relative to the task's due date."""

    before_due: Duration = Field(default='PT0S', validate_default=True)


class Task(Schema):
    """An open or finished task as calcify holds it: native fields plus calcify's ``X-CALCIFY-*`` properties."""

    list_id: ListId
    uid: TaskUid
    etag: ETag
    summary: str
    description: str | None = None
    due: DueDate | None = None
    start: DueDate | None = None
    status: TaskStatus = TaskStatus.NEEDS_ACTION
    completed: Time | None = None
    priority: Priority = 0
    categories: list[str] = []
    alarm: Alarm | None = None
    template_id: TemplateId | None = None
    """``X-CALCIFY-TEMPLATE``. ``None`` means a one-off task."""
    prev_uid: TaskUid | None = None
    """``X-CALCIFY-PREV``: the instance whose action created this one."""
    assignee: MemberId | None = None
    """``X-CALCIFY-ASSIGNEE``. ``None`` means unassigned, open to anyone to claim."""
    state: TaskState | None = None
    """``None`` is to do, and also what a finished task has."""
    blocked_reason: str | None = None
    one_time: bool = False
    """An instance outside its template's chain."""


class FinishedTask(Task):
    """A completed or skipped task, as ``GET /api/tasks/finished`` gives it."""

    finished_at: Time


class TaskCreate(Schema):
    """Body of ``POST /api/lists/{list}/tasks``: a one-off task."""

    summary: Summary
    description: str | None = None
    due: DueDate | None = None
    start: DueDate | None = None
    priority: Priority = 0
    categories: list[str] = []
    alarm: Alarm | None = None
    assignee: MemberId | None = None


class TaskPatch(Schema):
    """Body of ``PATCH /api/lists/{list}/tasks/{uid}``. Only the fields present are changed.

    ``null`` clears a field. ``summary`` can't be ``null``, empty or only whitespace.
    """

    summary: Summary = Field(default_factory=str)
    """The default is never read: the handler takes the summary only when the body names it."""
    description: str | None = None
    due: DueDate | None = None
    start: DueDate | None = None
    priority: Priority | None = None
    categories: list[str] | None = None
    alarm: Alarm | None = None
    assignee: MemberId | None = None
    state: TaskState | None = None
    """``null`` is to do."""
    blocked_reason: BlockedReason | None = None
    """Refused unless the task is blocked once patched. Leaving blocked removes it, named or not."""


class PostponeRequest(Schema):
    """Body of ``POST /api/lists/{list}/tasks/{uid}/postpone`` (design doc 6.4)."""

    due: DueDate


class InstanceCreate(Schema):
    """Body of ``POST /api/templates/{id}/instances``. Anything left out comes from the template."""

    list_id: ListId | None = None
    due: DueDate | None = None
    assignee: MemberId | None = None
    one_time: bool | None = None
    """Do the chore once: finishing the instance runs no actions. ``null`` is false."""


class WriteResult(Schema):
    """What a task mutation returns once the CalDAV write succeeds. The new state also arrives on the stream."""

    list_id: ListId
    uid: TaskUid
    etag: ETag


class SkipResult(WriteResult):
    """A ``WriteResult`` for the cancelled task, and the instance that follows it."""

    next: Task | None
    """``None`` if nothing follows it."""


# --- Templates ---------------------------------------------------------------------------------------------------

# A template's values end up on tasks calcify creates later, so what the codec could never write is refused here.

_TEXT_CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')


def _without_controls(text: str) -> str:
    if _TEXT_CONTROL.search(text):
        raise ValueError('holds a control character')
    return text


def _before_due(alarm: Alarm) -> Alarm:
    if alarm.before_due.is_negative:
        raise ValueError('the alarm is after the due date')
    return alarm


type TemplateText = Annotated[str, AfterValidator(_without_controls)]
TemplateSummary = Annotated[Summary, AfterValidator(_without_controls)]  # an assignment, as `Summary` is
type Category = Annotated[TemplateText, Field(min_length=1)]
type TemplateAlarm = Annotated[Alarm, AfterValidator(_before_due)]


class CalendarSchedule(Schema):
    """The schedule date is the next point of a repeating calendar pattern, as the weekend rule moves it, e.g. bins out
    every Tuesday."""

    kind: Literal['calendar'] = 'calendar'
    pattern: str
    """The value of an RRULE, such as ``FREQ=WEEKLY;BYDAY=TU``."""
    starts: date | None = None
    """The first day the pattern may fall on. ``null``, as when left out, until the chore is first made, which sets
    it."""
    time: TimeOfDay | None = None
    weekend: WeekendRule = WeekendRule.KEEP
    """Moves a point that falls on a weekend, which can be to a day before ``starts``."""


class AfterCompletionSchedule(Schema):
    """The schedule date is this long after the previous instance was completed, e.g. water plants 4 days later."""

    kind: Literal['after_completion'] = 'after_completion'
    interval: Interval
    time: TimeOfDay | None = None


class NoSchedule(Schema):
    """The schedule date is the day the instance is made."""

    kind: Literal['none'] = 'none'


type Schedule = Annotated[CalendarSchedule | AfterCompletionSchedule | NoSchedule, Field(discriminator='kind')]


class FixedAssignee(Schema):
    kind: Literal['fixed'] = 'fixed'
    member: MemberId


def _distinct(members: list[MemberId]) -> list[MemberId]:
    if len(set(members)) != len(members):
        raise ValueError('a rotation names a member twice')
    return members


class RotationAssignee(Schema):
    """The next member after the previous instance's assignee, in this order."""

    kind: Literal['rotation'] = 'rotation'
    members: Annotated[list[MemberId], Field(min_length=1), AfterValidator(_distinct)]


class NoAssignee(Schema):
    """Nobody: the instance is unassigned and anyone can claim it."""

    kind: Literal['nobody'] = 'nobody'


type AssigneeRule = Annotated[FixedAssignee | RotationAssignee | NoAssignee, Field(discriminator='kind')]


class ScheduleDue(Schema):
    """Due per the created template's own schedule and due rule."""

    kind: Literal['schedule'] = 'schedule'


def _not_negative(offset: CalendarDuration) -> CalendarDuration:
    if offset.is_negative:
        raise ValueError('the offset is negative')
    return offset


class OffsetDue(Schema):
    """Due a fixed offset after the trigger, e.g. 4 hours."""

    kind: Literal['offset'] = 'offset'
    offset: Annotated[Duration, AfterValidator(_not_negative)]


type ActionDue = Annotated[ScheduleDue | OffsetDue, Field(discriminator='kind')]


class SameDay(Schema):
    """Due on the schedule date."""

    kind: Literal['same_day'] = 'same_day'


class DueWindow(Schema):
    """Due a number of days after the schedule date."""

    kind: Literal['window'] = 'window'
    length: Duration


class NoDeadline(Schema):
    """No due date."""

    kind: Literal['no_deadline'] = 'no_deadline'


type DueRule = Annotated[SameDay | DueWindow | NoDeadline, Field(discriminator='kind')]
"""A template's due rule: how its due date follows from its schedule date."""


class CreateAction(Schema):
    """Creates an instance of a template, which can be the template that owns the action."""

    kind: Literal['create'] = 'create'
    template_id: TemplateId | None = None
    """In a request, ``None`` means the template that owns the action. A response always has the id."""
    due: ActionDue = ScheduleDue()
    list_id: ListId | None = None
    """The list for the new instance. ``None`` means the created template's default list."""


class InstanceChanges(Schema):
    """The fields an update action sets. Only the fields present are changed, and only they are written back.

    ``null`` clears a field. ``summary`` can't be ``null``, empty or only whitespace.
    """

    summary: TemplateSummary = Field(default_factory=str)
    """The default is never read: a field left out is kept."""
    description: TemplateText | None = None
    priority: Priority | None = None
    categories: list[Category] | None = None
    alarm: TemplateAlarm | None = None
    assignee: MemberId | None = None

    @model_serializer(mode='wrap')
    def _leave_out_kept(self, handler: SerializerFunctionWrapHandler):  # noqa: ANN202
        # A return annotation would replace the fields in the JSON schema of a response.
        fields: dict[str, Any] = handler(self)
        return {name: value for name, value in fields.items() if name in self.model_fields_set}


class UpdateAction(Schema):
    """Changes fields on the open instances of a template, such as reassigning them."""

    kind: Literal['update'] = 'update'
    template_id: TemplateId | None = None
    """As for ``CreateAction``."""
    changes: InstanceChanges


type Action = Annotated[CreateAction | UpdateAction, Field(discriminator='kind')]


class TemplateSettings(Schema):
    apply_edits_to_open_instances: bool = True
    """When off, edits to the template affect only instances created afterwards (design doc 6.6)."""


class TemplateCreate(Schema):
    """Body of ``POST /api/templates``."""

    summary: TemplateSummary
    description: TemplateText | None = None
    priority: Priority = 0
    categories: list[Category] = []
    alarm: TemplateAlarm | None = None
    list_id: ListId
    """Default list for the template's instances."""
    schedule: Schedule = NoSchedule()
    due_rule: DueRule = SameDay()
    assignee: AssigneeRule = NoAssignee()
    """Who a new instance goes to."""
    on_completed: list[Action] = []
    """Actions run in order when an instance is completed."""
    settings: TemplateSettings = TemplateSettings()


class TemplatePatch(Schema):
    """Body of ``PATCH /api/templates/{id}``. Only the fields present are changed.

    ``null`` clears ``description`` and ``alarm``, makes ``priority`` 0 and ``categories`` empty, and is refused for
    the other fields.
    """

    summary: TemplateSummary = Field(default_factory=str)
    """The default is never read, nor are those of ``list_id``, ``schedule``, ``due_rule``, ``assignee``,
    ``on_completed`` and ``settings``.
    """
    description: TemplateText | None = None
    priority: Priority | None = None
    categories: list[Category] | None = None
    alarm: TemplateAlarm | None = None
    list_id: ListId = Field(default_factory=str)
    schedule: Schedule = Field(default_factory=NoSchedule)
    due_rule: DueRule = Field(default_factory=SameDay)
    assignee: AssigneeRule = Field(default_factory=NoAssignee)
    on_completed: list[Action] = Field(default_factory=list)
    settings: TemplateSettings = Field(default_factory=TemplateSettings)


class Template(TemplateCreate):
    id: TemplateId


# --- Schedule preview (POST /api/schedules/preview) --------------------------------------------------------------


class SchedulePreviewRequest(Schema):
    """Body of ``POST /api/schedules/preview``."""

    schedule: Schedule
    due_rule: DueRule
    day: Annotated[date, Field(ge=date(START_YEARS.start, 1, 1), le=date(START_YEARS[-1], 12, 31))]
    """The day to count from, in the years a schedule's ``starts`` may be in."""


class ScheduleDate(Schema):
    """One of the dates a schedule would give."""

    schedule_date: date
    due: DueDate | None
    """``None`` with no deadline."""


# --- Status (GET /api/status) ------------------------------------------------------------------------------------


class LastSync(Schema):
    """The last sync pass to end."""

    began: Time
    complete: bool
    """The lists were looked up and every one of them was synced."""
    cause: SyncCause


class PushStatus(Schema):
    connected: bool
    """The JMAP event stream is open."""
    healthy: bool
    """The open stream has proved healthy."""


class SyncStatus(Schema):
    """How syncing is going (design doc 7.3)."""

    syncs: int
    """How many sync passes have ended since calcify started."""
    last_sync: LastSync | None
    """``None`` before the first."""
    push: PushStatus | None
    """``None`` where push is not set up."""


# --- Event stream (GET /api/events) ------------------------------------------------------------------------------


class Snapshot(Schema):
    """Data of the ``snapshot`` event, the first event on every connection."""

    members: list[Member]
    lists: list[TaskList]
    templates: list[Template]
    tasks: list[Task]
    """Every open task."""
    timezone: str
    """The household's, as the IANA name in the config."""


class TaskRemoved(Schema):
    """Data of the ``task.removed`` event: a task left the open set."""

    list_id: ListId
    uid: TaskUid
    reason: TaskRemovedReason
