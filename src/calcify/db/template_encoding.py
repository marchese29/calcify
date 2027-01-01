"""The JSON a template is stored as, all but its id. Every later release has to read it.

Each member of a union has a ``kind``. In an update's changes a kept field is left out, and ``null`` clears one.
"""

from dataclasses import fields
from datetime import date
from datetime import time as TimeOfDay
from typing import Annotated, Literal, TypedDict, assert_never

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, PlainValidator, with_config

from calcify.model.duration import CalendarDuration, Months, parse_interval
from calcify.model.tasks import Alarm, TemplateId
from calcify.model.templates import (
    KEEP,
    Action,
    ActionDue,
    AfterCompletionSchedule,
    AssigneeRule,
    CalendarSchedule,
    CreateAction,
    DueRule,
    DueWindow,
    FixedAssignee,
    InstanceChanges,
    NoAssignee,
    NoDeadline,
    NoSchedule,
    OffsetDue,
    RotationAssignee,
    SameDay,
    Schedule,
    ScheduleDue,
    Template,
    UpdateAction,
    WeekendRule,
)


def _duration(value: object) -> CalendarDuration:
    match value:
        case CalendarDuration():  # from a model object
            return value
        case str():
            return CalendarDuration.parse(value)
        case _:
            raise ValueError(f'not a duration: {value!r}')


def _interval(value: object) -> CalendarDuration | Months:
    match value:
        case CalendarDuration() | Months():  # from a model object
            return value
        case str():
            return parse_interval(value)
        case _:
            raise ValueError(f'not a duration: {value!r}')


def _alarm(value: object) -> Alarm:
    return value if isinstance(value, Alarm) else Alarm(_duration(value))


def _alarm_text(alarm: Alarm) -> str:
    return str(alarm.before_due)


type _Duration = Annotated[CalendarDuration, PlainValidator(_duration), PlainSerializer(str)]
type _Interval = Annotated[CalendarDuration | Months, PlainValidator(_interval), PlainSerializer(str)]
type _Alarm = Annotated[Alarm, PlainValidator(_alarm), PlainSerializer(_alarm_text)]
"""Stored as the text of its duration."""


class _Stored(BaseModel):
    model_config = ConfigDict(extra='forbid')


class _CalendarSchedule(_Stored):
    kind: Literal['calendar']
    pattern: str
    starts: date | None
    time: TimeOfDay | None
    weekend: WeekendRule


class _AfterCompletionSchedule(_Stored):
    kind: Literal['after_completion']
    interval: _Interval
    time: TimeOfDay | None


class _NoSchedule(_Stored):
    kind: Literal['none']


type _Schedule = Annotated[_CalendarSchedule | _AfterCompletionSchedule | _NoSchedule, Field(discriminator='kind')]


class _SameDay(_Stored):
    kind: Literal['same_day']


class _DueWindow(_Stored):
    kind: Literal['window']
    length: _Duration


class _NoDeadline(_Stored):
    kind: Literal['no_deadline']


type _DueRule = Annotated[_SameDay | _DueWindow | _NoDeadline, Field(discriminator='kind')]


class _ScheduleDue(_Stored):
    kind: Literal['schedule']


class _OffsetDue(_Stored):
    kind: Literal['offset']
    offset: _Duration


type _ActionDue = Annotated[_ScheduleDue | _OffsetDue, Field(discriminator='kind')]


class _FixedAssignee(_Stored):
    kind: Literal['fixed']
    member: str


class _RotationAssignee(_Stored):
    kind: Literal['rotation']
    members: tuple[str, ...]


class _NoAssignee(_Stored):
    kind: Literal['nobody']


type _AssigneeRule = Annotated[_FixedAssignee | _RotationAssignee | _NoAssignee, Field(discriminator='kind')]


@with_config(ConfigDict(extra='forbid'))
class _InstanceChanges(TypedDict, total=False):
    summary: str
    description: str | None
    priority: int
    categories: tuple[str, ...]
    alarm: _Alarm | None
    assignee: str | None


class _CreateAction(_Stored):
    kind: Literal['create']
    template_id: str
    due: _ActionDue
    list_id: str | None


class _UpdateAction(_Stored):
    kind: Literal['update']
    template_id: str
    changes: _InstanceChanges


type _Action = Annotated[_CreateAction | _UpdateAction, Field(discriminator='kind')]


class _Template(_Stored):
    summary: str
    description: str | None
    priority: int
    categories: tuple[str, ...]
    alarm: _Alarm | None
    list_id: str
    schedule: _Schedule
    due_rule: _DueRule
    assignee: _AssigneeRule
    on_completed: tuple[_Action, ...]
    apply_edits_to_open_instances: bool


def encode_template(template: Template) -> str:
    return _Template(
        summary=template.summary,
        description=template.description,
        priority=template.priority,
        categories=template.categories,
        alarm=template.alarm,
        list_id=template.list_id,
        schedule=_stored_schedule(template.schedule),
        due_rule=_stored_due_rule(template.due_rule),
        assignee=_stored_assignee(template.assignee),
        on_completed=tuple(_stored_action(action) for action in template.on_completed),
        apply_edits_to_open_instances=template.apply_edits_to_open_instances,
    ).model_dump_json()


def decode_template(template_id: TemplateId, text: str) -> Template:
    """Raises ``ValueError`` for text that isn't a stored template."""
    stored = _Template.model_validate_json(text)
    return Template(
        id=template_id,
        summary=stored.summary,
        description=stored.description,
        priority=stored.priority,
        categories=stored.categories,
        alarm=stored.alarm,
        list_id=stored.list_id,
        schedule=_schedule(stored.schedule),
        due_rule=_due_rule(stored.due_rule),
        assignee=_assignee(stored.assignee),
        on_completed=tuple(_action(action) for action in stored.on_completed),
        apply_edits_to_open_instances=stored.apply_edits_to_open_instances,
    )


def _stored_schedule(schedule: Schedule) -> _Schedule:
    match schedule:
        case CalendarSchedule(pattern, starts, time, weekend):
            return _CalendarSchedule(kind='calendar', pattern=pattern, starts=starts, time=time, weekend=weekend)
        case AfterCompletionSchedule(interval, time):
            return _AfterCompletionSchedule(kind='after_completion', interval=interval, time=time)
        case NoSchedule():
            return _NoSchedule(kind='none')
        case _:
            assert_never(schedule)


def _schedule(stored: _Schedule) -> Schedule:
    match stored:
        case _CalendarSchedule():
            return CalendarSchedule(stored.pattern, stored.starts, stored.time, stored.weekend)
        case _AfterCompletionSchedule():
            return AfterCompletionSchedule(stored.interval, stored.time)
        case _NoSchedule():
            return NoSchedule()
        case _:
            assert_never(stored)


def _stored_due_rule(rule: DueRule) -> _DueRule:
    match rule:
        case SameDay():
            return _SameDay(kind='same_day')
        case DueWindow(length):
            return _DueWindow(kind='window', length=length)
        case NoDeadline():
            return _NoDeadline(kind='no_deadline')
        case _:
            assert_never(rule)


def _due_rule(stored: _DueRule) -> DueRule:
    match stored:
        case _SameDay():
            return SameDay()
        case _DueWindow():
            return DueWindow(stored.length)
        case _NoDeadline():
            return NoDeadline()
        case _:
            assert_never(stored)


def _stored_action(action: Action) -> _Action:
    match action:
        case CreateAction(template_id, due, list_id):
            return _CreateAction(kind='create', template_id=template_id, due=_stored_due(due), list_id=list_id)
        case UpdateAction(template_id, changes):
            named = {
                field.name: value for field in fields(changes) if (value := getattr(changes, field.name)) is not KEEP
            }
            return _UpdateAction.model_validate({'kind': 'update', 'template_id': template_id, 'changes': named})
        case _:
            assert_never(action)


def _action(stored: _Action) -> Action:
    match stored:
        case _CreateAction():
            return CreateAction(stored.template_id, _due(stored.due), stored.list_id)
        case _UpdateAction():
            return UpdateAction(stored.template_id, InstanceChanges(**stored.changes))
        case _:
            assert_never(stored)


def _stored_due(due: ActionDue) -> _ActionDue:
    match due:
        case ScheduleDue():
            return _ScheduleDue(kind='schedule')
        case OffsetDue(offset):
            return _OffsetDue(kind='offset', offset=offset)
        case _:
            assert_never(due)


def _due(stored: _ActionDue) -> ActionDue:
    match stored:
        case _ScheduleDue():
            return ScheduleDue()
        case _OffsetDue():
            return OffsetDue(stored.offset)
        case _:
            assert_never(stored)


def _stored_assignee(rule: AssigneeRule) -> _AssigneeRule:
    match rule:
        case FixedAssignee(member):
            return _FixedAssignee(kind='fixed', member=member)
        case RotationAssignee(members):
            return _RotationAssignee(kind='rotation', members=members)
        case NoAssignee():
            return _NoAssignee(kind='nobody')
        case _:
            assert_never(rule)


def _assignee(stored: _AssigneeRule) -> AssigneeRule:
    match stored:
        case _FixedAssignee():
            return FixedAssignee(stored.member)
        case _RotationAssignee():
            return RotationAssignee(stored.members)
        case _NoAssignee():
            return NoAssignee()
        case _:
            assert_never(stored)
