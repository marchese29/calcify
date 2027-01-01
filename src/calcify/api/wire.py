"""The model as it goes on the wire: API bodies and event stream events (design doc 7.1). No I/O."""

from collections.abc import Sequence
from dataclasses import dataclass, fields, replace
from typing import ClassVar, assert_never
from zoneinfo import ZoneInfo

from fastapi.sse import format_sse_event

from calcify.api import schemas
from calcify.model.changes import (
    Change,
    ListAdded,
    ListRemoved,
    ListUpdated,
    SyncFinished,
    TaskAdded,
    TaskDeleted,
    TaskUpdated,
    TemplateAdded,
    TemplateChange,
    TemplateDeleted,
    TemplateStarted,
    TemplateUpdated,
)
from calcify.model.tasks import Member, Task, TaskList, TaskRemovedReason, TaskStatus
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
)


def wire_member(member: Member) -> schemas.Member:
    return schemas.Member.model_validate(member, from_attributes=True)


def wire_me(member: Member, *, admin: bool) -> schemas.Me:
    return schemas.Me(id=member.id, name=member.name, admin=admin)


def wire_list(task_list: TaskList) -> schemas.TaskList:
    return schemas.TaskList.model_validate(task_list, from_attributes=True)


def wire_task(task: Task) -> schemas.Task:
    # a finished task has no state, whatever it holds (design doc 6.10)
    shown = task if task.is_open else replace(task, state=None, blocked_reason=None)
    return schemas.Task.model_validate(shown, from_attributes=True)


def wire_finished_task(task: Task) -> schemas.FinishedTask:
    """A finished task as sent, with the time it finished. Its ``finished_at`` must not be ``None``."""
    return schemas.FinishedTask.model_validate({**dict(wire_task(task)), 'finished_at': task.finished_at})


def wire_write_result(task: Task) -> schemas.WriteResult:
    """What a mutation answers for the task as it was written."""
    return schemas.WriteResult(list_id=task.list_id, uid=task.uid, etag=task.etag)


def wire_skip_result(skipped: Task, following: Task | None) -> schemas.SkipResult:
    """What a skip answers for the task it cancelled and the instance that follows it."""
    return schemas.SkipResult(
        list_id=skipped.list_id,
        uid=skipped.uid,
        etag=skipped.etag,
        next=None if following is None else wire_task(following),
    )


def wire_template(template: Template) -> schemas.Template:
    return schemas.Template(
        id=template.id,
        summary=template.summary,
        description=template.description,
        priority=template.priority,
        categories=list(template.categories),
        alarm=None if template.alarm is None else schemas.Alarm.model_validate(template.alarm, from_attributes=True),
        list_id=template.list_id,
        schedule=_wire_schedule(template.schedule),
        due_rule=_wire_due_rule(template.due_rule),
        assignee=_wire_assignee(template.assignee),
        on_completed=[_wire_action(action) for action in template.on_completed],
        settings=schemas.TemplateSettings(apply_edits_to_open_instances=template.apply_edits_to_open_instances),
    )


def _wire_schedule(schedule: Schedule) -> schemas.Schedule:
    match schedule:
        case CalendarSchedule():
            return schemas.CalendarSchedule.model_validate(schedule, from_attributes=True)
        case AfterCompletionSchedule():
            return schemas.AfterCompletionSchedule.model_validate(schedule, from_attributes=True)
        case NoSchedule():
            return schemas.NoSchedule()
        case _:
            assert_never(schedule)


def _wire_due_rule(rule: DueRule) -> schemas.DueRule:
    match rule:
        case SameDay():
            return schemas.SameDay()
        case DueWindow(length):
            return schemas.DueWindow(length=length)
        case NoDeadline():
            return schemas.NoDeadline()
        case _:
            assert_never(rule)


def _wire_action(action: Action) -> schemas.Action:
    match action:
        case CreateAction(template_id, due, list_id):
            return schemas.CreateAction(template_id=template_id, due=_wire_due(due), list_id=list_id)
        case UpdateAction(template_id, changes):
            return schemas.UpdateAction(template_id=template_id, changes=_wire_changes(changes))
        case _:
            assert_never(action)


def _wire_due(due: ActionDue) -> schemas.ActionDue:
    match due:
        case ScheduleDue():
            return schemas.ScheduleDue()
        case OffsetDue(offset):
            return schemas.OffsetDue(offset=offset)
        case _:
            assert_never(due)


def _wire_assignee(rule: AssigneeRule) -> schemas.AssigneeRule:
    match rule:
        case FixedAssignee(member):
            return schemas.FixedAssignee(member=member)
        case RotationAssignee(members):
            return schemas.RotationAssignee(members=list(members))
        case NoAssignee():
            return schemas.NoAssignee()
        case _:
            assert_never(rule)


def _wire_changes(changes: InstanceChanges) -> schemas.InstanceChanges:
    """A kept field is not named, so it is not written."""
    named = {field.name: value for field in fields(changes) if (value := getattr(changes, field.name)) is not KEEP}
    return schemas.InstanceChanges.model_validate(named, from_attributes=True)


@dataclass(frozen=True, slots=True)
class SnapshotEvent:
    name: ClassVar[str] = 'snapshot'
    data: schemas.Snapshot


@dataclass(frozen=True, slots=True)
class TaskUpsertedEvent:
    name: ClassVar[str] = 'task.upserted'
    data: schemas.Task


@dataclass(frozen=True, slots=True)
class TaskRemovedEvent:
    name: ClassVar[str] = 'task.removed'
    data: schemas.TaskRemoved


@dataclass(frozen=True, slots=True)
class MemberUpsertedEvent:
    name: ClassVar[str] = 'member.upserted'
    data: schemas.Member


@dataclass(frozen=True, slots=True)
class MemberRemovedEvent:
    name: ClassVar[str] = 'member.removed'
    data: schemas.Member
    """The member as it was."""


@dataclass(frozen=True, slots=True)
class ListUpsertedEvent:
    name: ClassVar[str] = 'list.upserted'
    data: schemas.TaskList


@dataclass(frozen=True, slots=True)
class ListRemovedEvent:
    name: ClassVar[str] = 'list.removed'
    data: schemas.TaskList
    """The list as it was."""


@dataclass(frozen=True, slots=True)
class TemplateUpsertedEvent:
    name: ClassVar[str] = 'template.upserted'
    data: schemas.Template


@dataclass(frozen=True, slots=True)
class TemplateRemovedEvent:
    name: ClassVar[str] = 'template.removed'
    data: schemas.Template
    """The template as it was."""


type Event = (
    SnapshotEvent
    | TaskUpsertedEvent
    | TaskRemovedEvent
    | MemberUpsertedEvent
    | MemberRemovedEvent
    | ListUpsertedEvent
    | ListRemovedEvent
    | TemplateUpsertedEvent
    | TemplateRemovedEvent
)


def snapshot_event(
    members: Sequence[Member],
    lists: Sequence[TaskList],
    templates: Sequence[Template],
    open_tasks: Sequence[Task],
    timezone: ZoneInfo,
) -> SnapshotEvent:
    return SnapshotEvent(
        schemas.Snapshot(
            members=[wire_member(member) for member in members],
            lists=[wire_list(task_list) for task_list in lists],
            templates=[wire_template(template) for template in templates],
            tasks=[wire_task(task) for task in open_tasks],
            timezone=timezone.key,
        )
    )


def change_event(change: Change) -> Event | None:
    """The event for a change, or ``None`` for one that sends nothing.

    Those are the end of a sync pass and a task change that leaves the set of open tasks as it was.
    """
    match change:
        case TaskAdded(task):
            return TaskUpsertedEvent(wire_task(task)) if task.is_open else None
        case TaskUpdated(before, after):
            match after.status:
                case TaskStatus.NEEDS_ACTION:
                    return TaskUpsertedEvent(wire_task(after))
                case TaskStatus.COMPLETED:
                    return _removed(after, TaskRemovedReason.COMPLETED) if before.is_open else None
                case TaskStatus.CANCELLED:
                    return _removed(after, TaskRemovedReason.SKIPPED) if before.is_open else None
                case _:
                    assert_never(after.status)
        case TaskDeleted(task):
            return _removed(task, TaskRemovedReason.DELETED) if task.is_open else None
        case ListAdded(task_list) | ListUpdated(after=task_list):
            return ListUpsertedEvent(wire_list(task_list))
        case ListRemoved(task_list):
            return ListRemovedEvent(wire_list(task_list))
        case SyncFinished():
            return None
        case _:
            assert_never(change)


def template_change_event(change: TemplateChange) -> Event:
    match change:
        case TemplateAdded(template) | TemplateUpdated(after=template) | TemplateStarted(template):
            return TemplateUpsertedEvent(wire_template(template))
        case TemplateDeleted(template):
            return TemplateRemovedEvent(wire_template(template))
        case _:
            assert_never(change)


def _removed(task: Task, reason: TaskRemovedReason) -> TaskRemovedEvent:
    return TaskRemovedEvent(schemas.TaskRemoved(list_id=task.list_id, uid=task.uid, reason=reason))


KEEP_ALIVE = format_sse_event(comment='keep-alive')
"""An SSE comment, which a client ignores."""


def encode(event: Event) -> bytes:
    """One ``event:`` line, one ``data:`` line and a blank line, with no ``id:`` or ``retry:``."""
    return format_sse_event(event=event.name, data_str=event.data.model_dump_json())
