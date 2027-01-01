"""Skipping a task: make the next instance of its template, then cancel it (design doc 5.7 and 6.4)."""

import logging
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from fastapi.concurrency import run_in_threadpool

from calcify.api.context import Context, holds_list
from calcify.api.template_bodies import UnknownId
from calcify.model.instances import next_after_skip
from calcify.model.ports import Conflict, NotFound, StoreError, TaskWriter, WrongStatus
from calcify.model.tasks import ListId, Task, TaskStatus, TaskUid

_log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Following:
    """The instance that follows a skipped task, as it is held."""

    task: Task
    created: bool
    """This skip created it."""


async def skip(context: Context, list_id: ListId, uid: TaskUid) -> tuple[Task, Task | None]:
    """Cancel an open task, once the next instance of its template is known to exist if it has one.

    Returns the cancelled task, and the instance that follows it as it was held before the cancel.
    """
    held = next((task for task in context.reader.tasks() if (task.list_id, task.uid) == (list_id, uid)), None)
    if held is None:
        raise NotFound(f'there is no task {uid!r} in list {list_id!r}')
    wanted = await _next_instance(context, _open(held))
    following = None if wanted is None else await _ensure_exists(context, wanted)
    try:
        # No `await` between the create's return and this call: a second skip that finds the instance held must queue
        # for the task's list behind this one, or it could cancel first and this one would delete the instance.
        cancelled = await context.writer.change(list_id, uid, _cancelled, if_match=None)
    except NotFound, WrongStatus:
        # another client finished or deleted the task first
        if following is not None and following.created:
            await _delete_created(context.writer, following.task)
        raise
    return cancelled, None if following is None else following.task


def _open(task: Task) -> Task:
    """``task``. ``WrongStatus`` unless it is open."""
    if not task.is_open:
        raise WrongStatus(f'task {task.uid!r} is not open')
    return task


def _cancelled(task: Task) -> Task:
    return replace(_open(task), status=TaskStatus.CANCELLED)


async def _next_instance(context: Context, task: Task) -> Task | None:
    """The instance to make when ``task`` is skipped now, if any."""
    if task.template_id is None:
        return None
    template = await run_in_threadpool(context.database.template, task.template_id)
    if template is None:
        return None
    members = await run_in_threadpool(context.database.members)
    skipped = datetime.fromtimestamp(int(context.clock()), UTC)
    return next_after_skip(task, template, members, skipped=skipped, timezone=context.timezone)


async def _ensure_exists(context: Context, following: Task) -> _Following:
    """Make ``following``, unless a list holds its UID. Returns the instance that has it."""

    def held() -> Task | None:
        return next((task for task in context.reader.tasks() if task.uid == following.uid), None)

    if (found := held()) is not None:
        return _Following(found, created=False)
    try:
        return _Following(await context.writer.create(following), created=True)
    except NotFound as error:
        # The list is not part of the path here, so it is an id that names nothing.
        raise UnknownId(str(error)) from error
    except Conflict as error:
        # The server has the UID, or the list is gone there and the copy is behind. Only a sync tells which.
        await context.writer.sync()
        if (found := held()) is not None:
            return _Following(found, created=False)
        if not await holds_list(context.feed, following.list_id):
            raise UnknownId(f'there is no task list {following.list_id!r}') from error
        raise StoreError(f'could not confirm that the next instance {following.uid!r} exists') from error


async def _delete_created(writer: TaskWriter, created: Task):
    """Delete the instance this skip created. If that fails it stays, and the answer to the skip is the same."""
    try:
        await writer.delete(created.list_id, created.uid, if_match=created.etag)
    except (Conflict, NotFound, WrongStatus) as error:
        _log.info('left the next instance %r, which somebody else has now: %s', created.uid, error)
    except StoreError as error:
        _log.warning('could not delete the next instance %r: %s', created.uid, error)
