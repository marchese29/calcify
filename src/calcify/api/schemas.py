"""Request and response bodies for the HTTP API (design doc section 7).

These are wire shapes only. They mirror the design doc's data model (sections 4 and 5) closely, but the server's
own domain objects will live elsewhere and be converted at the API boundary.
"""

from datetime import date, timedelta
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

type MemberId = str
"""Stable id of a household member, e.g. ``dan``. Never changes, even on rename."""

type ListId = str
"""Id of a CalDAV task list on the account."""

type TaskUid = str
"""The task's iCalendar UID. A task is identified by its list and its UID."""

type TemplateId = str
"""Id of a template in calcify's database."""

type ETag = str
"""The CalDAV ETag of a task, sent back as ``If-Match`` on writes."""

type DueDate = AwareDatetime | date
"""A day by default. A time is optional and always carries a timezone."""

type Priority = Annotated[int, Field(ge=0, le=9)]
"""iCalendar ``PRIORITY``: 0 is undefined, 1 is highest, 9 is lowest."""


class Schema(BaseModel):
    """Base for every API body: unknown fields are rejected rather than silently dropped."""

    model_config = ConfigDict(extra='forbid')


# --- Members, lists and sign-in ---------------------------------------------------------------------------------


class Member(Schema):
    id: MemberId
    name: str


class TaskList(Schema):
    id: ListId
    name: str


class LoginRequest(Schema):
    username: str
    password: str


# --- Tasks -------------------------------------------------------------------------------------------------------


class TaskStatus(StrEnum):
    """iCalendar ``STATUS``. ``CANCELLED`` is how calcify records a skipped instance."""

    NEEDS_ACTION = 'NEEDS-ACTION'
    COMPLETED = 'COMPLETED'
    CANCELLED = 'CANCELLED'


class Alarm(Schema):
    """A ``VALARM``: when phones notify, relative to the task's due date."""

    before_due: timedelta = timedelta(0)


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
    completed: AwareDatetime | None = None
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

    summary: str
    description: str | None = None
    due: DueDate | None = None
    start: DueDate | None = None
    priority: Priority = 0
    categories: list[str] = []
    alarm: Alarm | None = None
    assignee: MemberId | None = None


class TaskPatch(Schema):
    """Body of ``PATCH /lists/{list}/tasks/{uid}``. Only the fields present are changed; ``null`` clears a field."""

    summary: str | None = None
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
    interval: timedelta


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
    offset: timedelta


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


class TaskRemovedReason(StrEnum):
    COMPLETED = 'completed'
    SKIPPED = 'skipped'
    DELETED = 'deleted'


class TaskRemoved(Schema):
    """Data of the ``task.removed`` event: a task left the open set."""

    list_id: ListId
    uid: TaskUid
    reason: TaskRemovedReason
