"""Task mutations and history (design doc 7.2 and 7.3)."""

from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Header, status

from calcify.api import schemas
from calcify.api.context import AttachedContext
from calcify.api.refusals import answering_refusals
from calcify.api.schemas import ETag, ListId, PostponeRequest, TaskCreate, TaskPatch, TaskUid, WriteResult
from calcify.model.assignment import UnknownMember, assign
from calcify.model.ports import NotFound, TaskFeed
from calcify.model.tasks import Alarm, Task

router = APIRouter(prefix='/lists/{list_id}/tasks', tags=['tasks'])

type IfMatch = Annotated[ETag, Header()]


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
        alarm=None if body.alarm is None else Alarm(body.alarm.before_due),
    )


def _written(task: Task) -> WriteResult:
    return WriteResult(list_id=task.list_id, uid=task.uid, etag=task.etag)


async def _holds_list(feed: TaskFeed, list_id: ListId) -> bool:
    async with feed.subscribe() as subscription:
        return any(task_list.id == list_id for task_list in subscription.lists)


@router.post('', status_code=status.HTTP_201_CREATED)
async def create_task(list_id: ListId, body: TaskCreate, context: AttachedContext) -> WriteResult:
    """Create a one-off task, with an optional assignee."""
    with answering_refusals(takes_if_match=False):
        try:
            task = assign(_new_task(list_id, body), body.assignee, context.database.members())
        except UnknownMember:
            # An unknown list comes first, and only the write would find that out.
            if not await _holds_list(context.feed, list_id):
                raise NotFound(f'there is no task list {list_id!r}') from None
            raise
        return _written(await context.writer.create(task))


@router.patch('/{uid}')
async def update_task(list_id: ListId, uid: TaskUid, body: TaskPatch, if_match: IfMatch) -> WriteResult:
    """Change fields on a task. A stale ``If-Match`` returns 412."""
    raise NotImplementedError


@router.delete('/{uid}', status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(list_id: ListId, uid: TaskUid, if_match: IfMatch) -> None:
    """Delete a task. Deleting an open instance stops its chore (design doc 6.7)."""
    raise NotImplementedError


@router.post('/{uid}/complete')
async def complete_task(list_id: ListId, uid: TaskUid) -> WriteResult:
    """Complete a task and run its template's completed trigger straight away."""
    raise NotImplementedError


@router.post('/{uid}/reopen')
async def reopen_task(list_id: ListId, uid: TaskUid, if_match: IfMatch) -> WriteResult:
    """Set a completed task back to open. A stale ``If-Match`` returns 412."""
    raise NotImplementedError


@router.post('/{uid}/postpone')
async def postpone_task(list_id: ListId, uid: TaskUid, body: PostponeRequest) -> WriteResult:
    """Move a task to a new due date, optionally shifting its template's schedule."""
    raise NotImplementedError


@router.post('/{uid}/skip')
async def skip_task(list_id: ListId, uid: TaskUid) -> WriteResult:
    """Cancel a task and create its template's next instance. Returns the cancelled task's new ETag."""
    raise NotImplementedError


@router.get('/{uid}/history')
async def task_history(list_id: ListId, uid: TaskUid) -> list[schemas.Task]:
    """Earlier instances in the task's chain, newest first."""
    raise NotImplementedError
