"""The model as it goes on the wire: API bodies and event stream events (design doc 7.1). No I/O."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import ClassVar, assert_never

from fastapi.sse import format_sse_event

from calcify.api import schemas
from calcify.model.changes import (
    Change,
    ListAdded,
    ListRemoved,
    ListUpdated,
    TaskAdded,
    TaskDeleted,
    TaskUpdated,
)
from calcify.model.tasks import Member, Task, TaskList, TaskRemovedReason, TaskStatus


def wire_member(member: Member) -> schemas.Member:
    return schemas.Member.model_validate(member, from_attributes=True)


def wire_list(task_list: TaskList) -> schemas.TaskList:
    return schemas.TaskList.model_validate(task_list, from_attributes=True)


def wire_task(task: Task) -> schemas.Task:
    return schemas.Task.model_validate(task, from_attributes=True)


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


type Event = (
    SnapshotEvent
    | TaskUpsertedEvent
    | TaskRemovedEvent
    | MemberUpsertedEvent
    | MemberRemovedEvent
    | ListUpsertedEvent
    | ListRemovedEvent
)


def snapshot_event(members: Sequence[Member], lists: Sequence[TaskList], open_tasks: Sequence[Task]) -> SnapshotEvent:
    return SnapshotEvent(
        schemas.Snapshot(
            members=[wire_member(member) for member in members],
            lists=[wire_list(task_list) for task_list in lists],
            templates=[],
            tasks=[wire_task(task) for task in open_tasks],
        )
    )


def change_event(change: Change) -> Event | None:
    """The event for a change, or ``None`` for a task change that leaves the set of open tasks as it was."""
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
        case _:
            assert_never(change)


def _removed(task: Task, reason: TaskRemovedReason) -> TaskRemovedEvent:
    return TaskRemovedEvent(schemas.TaskRemoved(list_id=task.list_id, uid=task.uid, reason=reason))


KEEP_ALIVE = format_sse_event(comment='keep-alive')
"""An SSE comment, which a client ignores."""


def encode(event: Event) -> bytes:
    """One ``event:`` line, one ``data:`` line and a blank line, with no ``id:`` or ``retry:``."""
    return format_sse_event(event=event.name, data_str=event.data.model_dump_json())
