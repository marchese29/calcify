"""Task mutations and history (design doc 7.2 and 7.3)."""

from typing import Annotated

from fastapi import APIRouter, Header, status

from calcify.api.schemas import ETag, ListId, PostponeRequest, Task, TaskCreate, TaskPatch, TaskUid, WriteResult

router = APIRouter(prefix='/lists/{list_id}/tasks', tags=['tasks'])

type IfMatch = Annotated[ETag, Header()]


@router.post('', status_code=status.HTTP_201_CREATED)
async def create_task(list_id: ListId, body: TaskCreate) -> WriteResult:
    """Create a one-off task, with an optional assignee."""
    raise NotImplementedError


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
async def task_history(list_id: ListId, uid: TaskUid) -> list[Task]:
    """Earlier instances in the task's chain, newest first."""
    raise NotImplementedError
