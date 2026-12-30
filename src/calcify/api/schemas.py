"""Request and response bodies for the HTTP API (design doc section 7).

These are wire shapes only. They mirror the design doc's data model (sections 4 and 5) closely, but the server's
own domain objects live in ``calcify.model`` and are converted at the API boundary.
"""

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field
from pydantic import PlainSerializer, PlainValidator, WithJsonSchema

from calcify.model.duration import CalendarDuration
from calcify.model.tasks import ETag, ListId, MemberId, TaskRemovedReason, TaskStatus, TaskUid, TemplateId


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

type Priority = Annotated[int, Field(ge=0, le=9)]
"""iCalendar ``PRIORITY``: 0 is undefined, 1 is highest, 9 is lowest."""

Summary = Annotated[str, Field(pattern=r'\S')]
"""A task's title as a request gives it, with something in it besides whitespace. It is stored as sent."""
# Not a `type` statement, which would publish a reference in place of a string in the JSON schema.


class Schema(BaseModel):
    """Base for every API body: unknown fields are rejected rather than silently dropped."""

    model_config = ConfigDict(extra='forbid')


# --- Members and lists -------------------------------------------------------------------------------------------


class Member(Schema):
    id: MemberId
    name: str


class MemberPatch(Schema):
    """Body of ``PATCH /members/{id}``."""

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


class TaskCreate(Schema):
    """Body of ``POST /lists/{list}/tasks``: a one-off task."""

    summary: Summary
    description: str | None = None
    due: DueDate | None = None
    start: DueDate | None = None
    priority: Priority = 0
    categories: list[str] = []
    alarm: Alarm | None = None
    assignee: MemberId | None = None


class TaskPatch(Schema):
    """Body of ``PATCH /lists/{list}/tasks/{uid}``. Only the fields present are changed.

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


class PostponeRequest(Schema):
    """Body of ``POST /lists/{list}/tasks/{uid}/postpone`` (design doc 6.4)."""

    due: DueDate
    shift_schedule: bool = False
    """Also shift the template's schedule, so later instances move too."""


class InstanceCreate(Schema):
    """Body of ``POST /templates/{id}/instances``. Anything left out comes from the template."""

    list_id: ListId | None = None
    due: DueDate | None = None
    assignee: MemberId | None = None


class WriteResult(Schema):
    """What a task mutation returns once the CalDAV write succeeds. The new state also arrives on the stream."""

    list_id: ListId
    uid: TaskUid
    etag: ETag


# --- Templates ---------------------------------------------------------------------------------------------------


class CalendarSchedule(Schema):
    """Due at the next point of a repeating calendar pattern, e.g. bins out every Tuesday."""

    kind: Literal['calendar'] = 'calendar'
    pattern: str
    """The repeating pattern. Its syntax is not decided yet."""


class AfterCompletionSchedule(Schema):
    """Due a fixed duration after the previous instance was completed, e.g. water plants 4 days after last done."""

    kind: Literal['after_completion'] = 'after_completion'
    interval: Duration


class NoSchedule(Schema):
    """No due date: the instance is always available."""

    kind: Literal['none'] = 'none'


type Schedule = Annotated[CalendarSchedule | AfterCompletionSchedule | NoSchedule, Field(discriminator='kind')]


class FixedAssignee(Schema):
    kind: Literal['fixed'] = 'fixed'
    member: MemberId


class RotationAssignee(Schema):
    """The next member after the previous instance's assignee, in this order."""

    kind: Literal['rotation'] = 'rotation'
    members: Annotated[list[MemberId], Field(min_length=1)]


class NoAssignee(Schema):
    """Nobody: the instance is unassigned and anyone can claim it."""

    kind: Literal['nobody'] = 'nobody'


type AssigneeRule = Annotated[FixedAssignee | RotationAssignee | NoAssignee, Field(discriminator='kind')]


class ScheduleDue(Schema):
    """Due per the created template's own schedule."""

    kind: Literal['schedule'] = 'schedule'


class OffsetDue(Schema):
    """Due a fixed offset after the trigger, e.g. 4 hours."""

    kind: Literal['offset'] = 'offset'
    offset: Duration


type DueRule = Annotated[ScheduleDue | OffsetDue, Field(discriminator='kind')]


class CreateAction(Schema):
    """Creates an instance of a template, which can be the template that owns the action."""

    kind: Literal['create'] = 'create'
    template_id: TemplateId
    due: DueRule = ScheduleDue()
    list_id: ListId | None = None
    """The list for the new instance. ``None`` means the created template's default list."""
    assignee: AssigneeRule = NoAssignee()


class UpdateAction(Schema):
    """Changes fields on the open instances of a template, such as reassigning them."""

    kind: Literal['update'] = 'update'
    template_id: TemplateId
    changes: TaskPatch


type Action = Annotated[CreateAction | UpdateAction, Field(discriminator='kind')]


class TemplateSettings(Schema):
    apply_edits_to_open_instances: bool = True
    """When off, edits to the template affect only instances created afterwards (design doc 6.6)."""


class TemplateCreate(Schema):
    """Body of ``POST /templates``."""

    summary: str
    description: str | None = None
    priority: Priority = 0
    categories: list[str] = []
    alarm: Alarm | None = None
    list_id: ListId
    """Default list for the template's instances."""
    schedule: Schedule = NoSchedule()
    on_completed: list[Action] = []
    """Actions run in order when an instance is completed."""
    settings: TemplateSettings = TemplateSettings()


class TemplatePatch(Schema):
    """Body of ``PATCH /templates/{id}``. Only the fields present are changed."""

    summary: str | None = None
    description: str | None = None
    priority: Priority | None = None
    categories: list[str] | None = None
    alarm: Alarm | None = None
    list_id: ListId | None = None
    schedule: Schedule | None = None
    on_completed: list[Action] | None = None
    settings: TemplateSettings | None = None


class Template(TemplateCreate):
    id: TemplateId


# --- Event stream (GET /events) ----------------------------------------------------------------------------------


class Snapshot(Schema):
    """Data of the ``snapshot`` event, the first event on every connection."""

    members: list[Member]
    lists: list[TaskList]
    templates: list[Template]
    tasks: list[Task]
    """Every open task."""


class TaskRemoved(Schema):
    """Data of the ``task.removed`` event: a task left the open set."""

    list_id: ListId
    uid: TaskUid
    reason: TaskRemovedReason
