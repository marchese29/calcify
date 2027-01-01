"""Task mutations and history (design doc 7.2 and 7.3)."""

from collections.abc import Collection
from dataclasses import replace
from datetime import UTC, datetime
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Header, status

from calcify.api import schemas
from calcify.api.context import AttachedContext, holds_list
from calcify.api.history import earlier_instances, finished_since
from calcify.api.refusals import answering_refusals
from calcify.api.schemas import (
    ETag,
    ListId,
    PostponeRequest,
    SkipResult,
    TaskCreate,
    TaskPatch,
    TaskUid,
    TemplateId,
    WriteResult,
)
from calcify.api.skip import skip, unskip
from calcify.api.wire import wire_finished_task, wire_skip_result, wire_task, wire_write_result
from calcify.model.assignment import UnknownMember, assign
from calcify.model.ports import NotFound, UnwritableTask, WrongStatus
from calcify.model.schedules import postponed
from calcify.model.tasks import Alarm, Member, Task, TaskState, TaskStatus

router = APIRouter(prefix='/lists/{list_id}/tasks', tags=['tasks'])
finished_router = APIRouter(prefix='/tasks', tags=['tasks'])
"""Finished tasks, which are asked for across every list."""

type IfMatch = Annotated[ETag, Header()]


def _alarm(alarm: schemas.Alarm | None) -> Alarm | None:
    return None if alarm is None else Alarm(alarm.before_due)


def _new_task(list_id: ListId, body: TaskCreate) -> Task:
    """An open, unassigned task with a new UID, not yet stored."""
    return Task(
        list_id=list_id,
        uid=str(uuid4()),
        etag='',
        summary=body.summary,
        description=body.description,
        due=body.due,
        start=body.start,
        priority=body.priority,
        categories=tuple(body.categories),
        alarm=_alarm(body.alarm),
    )


def _edited(task: Task, patch: TaskPatch, members: Collection[Member]) -> Task:
    """``task`` with the fields ``patch`` names changed. ``WrongStatus`` for a finished task, whatever it names.

    Leaving blocked removes the reason. ``UnwritableTask`` for a reason on a task that is not left blocked.
    """
    if not task.is_open:
        raise WrongStatus(f'task {task.uid!r} is not open')
    named = patch.model_fields_set
    state = patch.state if 'state' in named else task.state
    kept_reason = task.blocked_reason if state == TaskState.BLOCKED else None
    reason = patch.blocked_reason if 'blocked_reason' in named else kept_reason
    if reason is not None and state != TaskState.BLOCKED:
        raise UnwritableTask('a blocked reason on a task that is not blocked')
    edited = replace(
        task,
        summary=patch.summary if 'summary' in named else task.summary,
        description=patch.description if 'description' in named else task.description,
        due=patch.due if 'due' in named else task.due,
        start=patch.start if 'start' in named else task.start,
        priority=(patch.priority or 0) if 'priority' in named else task.priority,
        categories=tuple(patch.categories or ()) if 'categories' in named else task.categories,
        alarm=_alarm(patch.alarm) if 'alarm' in named else task.alarm,
        state=state,
        blocked_reason=reason,
    )
    # Left out, the assignee is not checked, so an id that names no member survives the edit.
    return assign(edited, patch.assignee, members) if 'assignee' in named else edited


def _completed(task: Task, at: datetime) -> Task:
    """``task`` completed at ``at``. ``WrongStatus`` unless it is open."""
    if not task.is_open:
        raise WrongStatus(f'task {task.uid!r} is not open')
    return replace(task, status=TaskStatus.COMPLETED, completed=at)


def _reopened(task: Task) -> Task:
    """``task`` open again. ``WrongStatus`` unless it is completed, so a cancelled task stays cancelled."""
    if task.status != TaskStatus.COMPLETED:
        raise WrongStatus(f'task {task.uid!r} is not completed')
    return replace(task, status=TaskStatus.NEEDS_ACTION, completed=None)


@router.post('', status_code=status.HTTP_201_CREATED)
async def create_task(list_id: ListId, body: TaskCreate, context: AttachedContext) -> WriteResult:
    """Create a one-off task, with an optional assignee."""
    with answering_refusals(takes_if_match=False):
        try:
            task = assign(_new_task(list_id, body), body.assignee, context.database.members())
        except UnknownMember:
            # An unknown list comes first, and only the write would find that out.
            if not await holds_list(context.feed, list_id):
                raise NotFound(f'there is no task list {list_id!r}') from None
            raise
        return wire_write_result(await context.writer.create(task))


@router.patch('/{uid}')
async def update_task(
    list_id: ListId, uid: TaskUid, body: TaskPatch, if_match: IfMatch, context: AttachedContext
) -> WriteResult:
    """Change fields on an open task, its assignee and state included. A stale ``If-Match`` returns 412."""
    members = context.database.members()
    with answering_refusals(takes_if_match=True):
        task = await context.writer.change(list_id, uid, lambda held: _edited(held, body, members), if_match=if_match)
        return wire_write_result(task)


@router.delete('/{uid}', status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(list_id: ListId, uid: TaskUid, if_match: IfMatch, context: AttachedContext) -> None:
    """Delete an open task. A stale ``If-Match`` returns 412."""
    with answering_refusals(takes_if_match=True):
        await context.writer.delete(list_id, uid, if_match=if_match)


@router.post('/{uid}/complete')
async def complete_task(list_id: ListId, uid: TaskUid, context: AttachedContext) -> WriteResult:
    """Complete an open task. No ``If-Match``: it applies to the task as it now is."""
    # Read once, so that a change that is reapplied keeps the time the member asked.
    at = datetime.fromtimestamp(int(context.clock()), UTC)
    with answering_refusals(takes_if_match=False):
        task = await context.writer.change(list_id, uid, lambda held: _completed(held, at), if_match=None)
        return wire_write_result(task)


@router.post('/{uid}/reopen')
async def reopen_task(list_id: ListId, uid: TaskUid, if_match: IfMatch, context: AttachedContext) -> WriteResult:
    """Set a completed task back to open. A stale ``If-Match`` returns 412."""
    with answering_refusals(takes_if_match=True):
        return wire_write_result(await context.writer.change(list_id, uid, _reopened, if_match=if_match))


@router.post('/{uid}/postpone')
async def postpone_task(list_id: ListId, uid: TaskUid, body: PostponeRequest, context: AttachedContext) -> WriteResult:
    """Move a task to a new due date. Its template's schedule is not changed. No ``If-Match``, as on completing.

    A day given for a task due at a time keeps that time of day.
    """
    with answering_refusals(takes_if_match=False):
        task = await context.writer.change(
            list_id, uid, lambda held: postponed(held, body.due, context.timezone), if_match=None
        )
        return wire_write_result(task)


@router.post('/{uid}/skip')
async def skip_task(list_id: ListId, uid: TaskUid, context: AttachedContext) -> SkipResult:
    """Cancel a task and create its template's next instance.

    Returns the cancelled task's new ETag and the instance that follows it. No ``If-Match``, as on completing.
    """
    with answering_refusals(takes_if_match=False):
        return wire_skip_result(*await skip(context, list_id, uid))


@router.post('/{uid}/unskip')
async def unskip_task(list_id: ListId, uid: TaskUid, if_match: IfMatch, context: AttachedContext) -> WriteResult:
    """Take a skip back. Returns the reopened task's new ETag. A stale ``If-Match`` returns 412."""
    with answering_refusals(takes_if_match=True):
        return wire_write_result(await unskip(context, list_id, uid, if_match=if_match))


@finished_router.get('/finished')
async def finished_tasks(
    since: schemas.Time, context: AttachedContext, template: TemplateId | None = None
) -> list[schemas.FinishedTask]:
    """The tasks completed or skipped at ``since`` or later, newest first, or only those of ``template``."""
    return [wire_finished_task(task) for task in finished_since(context.reader.tasks(), since, template)]


@router.get('/{uid}/history')
async def task_history(list_id: ListId, uid: TaskUid, context: AttachedContext) -> list[schemas.Task]:
    """Earlier instances in the task's chain, newest first."""
    with answering_refusals(takes_if_match=False):
        return [wire_task(task) for task in earlier_instances(context.reader.tasks(), list_id, uid)]
