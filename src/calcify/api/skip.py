"""Skipping a task and taking that back (design doc 5.7 and 6.4).

A skip makes the next instance of the task's template, then cancels the task.
"""

import logging
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import partial

from fastapi.concurrency import run_in_threadpool

from calcify.api.context import Context, holds_list
from calcify.api.template_bodies import UnknownId
from calcify.model.first_dates import saved_first_date
from calcify.model.instances import action_after_skip, next_after_skip, skip_uid
from calcify.model.ports import Conflict, NotFound, StoreError, WrongStatus
from calcify.model.schedules import followed
from calcify.model.tasks import ETag, ListId, Task, TaskStatus, TaskUid
from calcify.model.templates import Template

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
    async with context.skipping:
        wanted = await _next_instance(context, _open(_held(context, list_id, uid)))
        following = None if wanted is None else await _ensure_exists(context, wanted)
        try:
            cancelled = await context.writer.change(list_id, uid, _cancelled, if_match=None)
        except NotFound, WrongStatus:
            # another client finished or deleted the task first
            if following is not None and following.created:
                await _delete_created(context, following.task)
            raise
    return cancelled, None if following is None else following.task


async def unskip(context: Context, list_id: ListId, uid: TaskUid, *, if_match: ETag) -> Task:
    """Reopen a cancelled task, then delete the instance its skip made, unless somebody has changed that since.

    Returns the reopened task. The instance stays if the task's template is gone.
    """
    async with context.skipping:
        # Looked up before the reopening, so that a database fault changes nothing.
        template = await _template_of(context, _held(context, list_id, uid))
        reopened = await context.writer.change(list_id, uid, _uncancelled, if_match=if_match)
        if template is not None:
            await _delete_following(context, reopened)
    return reopened


def _held(context: Context, list_id: ListId, uid: TaskUid) -> Task:
    held = next((task for task in context.reader.tasks() if (task.list_id, task.uid) == (list_id, uid)), None)
    if held is None:
        raise NotFound(f'there is no task {uid!r} in list {list_id!r}')
    return held


def _open(task: Task) -> Task:
    """``task``. ``WrongStatus`` unless it is open."""
    if not task.is_open:
        raise WrongStatus(f'task {task.uid!r} is not open')
    return task


def _cancelled(task: Task) -> Task:
    return replace(_open(task), status=TaskStatus.CANCELLED)


def _uncancelled(task: Task) -> Task:
    """``task`` open again. ``WrongStatus`` unless it is cancelled."""
    if task.status != TaskStatus.CANCELLED:
        raise WrongStatus(f'task {task.uid!r} is not cancelled')
    # another client may have left a `COMPLETED` on it
    return replace(task, status=TaskStatus.NEEDS_ACTION, completed=None)


async def _template_of(context: Context, task: Task) -> Template | None:
    if task.template_id is None:
        return None
    return await run_in_threadpool(context.database.template, task.template_id)


async def _next_instance(context: Context, task: Task) -> Task | None:
    """The instance to make when ``task`` is skipped now, if any."""
    template = await _template_of(context, task)
    if template is None:
        return None
    skipped = datetime.fromtimestamp(int(context.clock()), UTC)
    uid = skip_uid(task.uid)
    # saved before the instance is made, and only if this skip is to make one
    if action_after_skip(task, template) is not None and all(held.uid != uid for held in context.reader.tasks()):
        day = skipped.astimezone(context.timezone).date()
        template = await saved_first_date(template, partial(followed, day=day), context.templates)
        if template is None:
            return None
    members = await run_in_threadpool(context.database.members)
    tasks = context.reader.tasks()
    # it asks `action_after_skip` again, as the template that came back from the save can have had its actions edited
    return next_after_skip(task, template, members, tasks, skipped=skipped, timezone=context.timezone)


async def _ensure_exists(context: Context, following: Task) -> _Following:
    """Make ``following``, unless a list holds its UID. Returns the instance that has it."""

    def held() -> Task | None:
        return next((task for task in context.reader.tasks() if task.uid == following.uid), None)

    if (found := held()) is not None:
        return _Following(found, created=False)
    try:
        created = await context.writer.create(following)
        # No `await` since the create, so no write of calcify's own can come first and fail to move the ETag on.
        context.kept_etags.keep(created)
        return _Following(created, created=True)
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


async def _delete_created(context: Context, created: Task):
    """Delete the instance this skip created. If that fails it stays, and the answer to the skip is the same."""
    try:
        await context.writer.delete(created.list_id, created.uid, if_match=created.etag)
    except (Conflict, NotFound, WrongStatus) as error:
        _log.info('left the next instance %r, which somebody else has now: %s', created.uid, error)
    except StoreError as error:
        _log.warning('could not delete the next instance %r: %s', created.uid, error)
    else:
        context.kept_etags.forget(created)


async def _delete_following(context: Context, skipped: Task):
    """Delete the instance that the skip of ``skipped`` made, if it is untouched. If that fails it stays."""
    uid = skip_uid(skipped.uid)
    refused: ETag | None = None
    while True:
        tasks = context.reader.tasks()
        following = next((task for task in tasks if (task.uid, task.prev_uid) == (uid, skipped.uid)), None)
        # A write of calcify's own may have won the race for the list, so a refusal is tried again at a newer ETag.
        if following is None or following.etag == refused or not context.kept_etags.is_untouched(following):
            _log.info('left the next instance %r, which is gone or was changed', uid)
            return
        try:
            await context.writer.delete(following.list_id, uid, if_match=following.etag)
        except Conflict, NotFound:
            refused = following.etag
        except StoreError as error:
            _log.warning('could not delete the next instance %r: %s', uid, error)
            return
        else:
            context.kept_etags.forget(following)
            return
