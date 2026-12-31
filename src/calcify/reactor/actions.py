"""What a completed trigger's actions write, and what un-completing deletes (design doc 5.3, 5.6 and 6.7)."""

import logging
from collections.abc import Callable, Collection, Sequence
from contextlib import suppress
from dataclasses import replace
from datetime import UTC
from functools import partial
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from calcify.model.assignment import UnknownMember, assign, next_assignee
from calcify.model.instances import new_instance
from calcify.model.ports import Conflict, Definitions, NotFound, TaskReader, TaskWriter
from calcify.model.schedules import next_due, offset_due
from calcify.model.tasks import DueDate, ListId, Member, Task, TaskUid, TemplateId
from calcify.model.templates import (
    KEEP,
    Action,
    CreateAction,
    InstanceChanges,
    OffsetDue,
    ScheduleDue,
    Template,
    UpdateAction,
)
from calcify.reactor.follow_ups import FollowUps
from calcify.reactor.reactor import Write
from calcify.reactor.steps import Completion

_log = logging.getLogger(__name__)

# Neither this nor the form of the name may change: a restart would then create follow-ups again.
_NAMESPACE = UUID('c26fe224-dc66-4db6-88e3-166467825cd3')


def _derived_uid(position: int, completion: Completion) -> TaskUid:
    """The UID of what the action at ``position`` creates for this completion."""
    instance = completion.instance
    # The instance's own time: `completion.at` is the clock's when it has none, which a restart would change.
    time = '' if instance.completed is None else f'{instance.completed.astimezone(UTC):%Y%m%dT%H%M%SZ}'
    # the UID last, as it may hold any character
    return str(uuid5(_NAMESPACE, f'{position}:{time}:{instance.uid}'))


def _is_open_instance(task: Task, template_id: TemplateId) -> bool:
    return task.is_open and task.template_id == template_id


def _updated(task: Task, changes: InstanceChanges, members: Collection[Member]) -> Task:
    """``task`` with as much of ``changes`` as it can take."""
    updated = replace(
        task,
        summary=task.summary if changes.summary is KEEP else changes.summary,
        description=task.description if changes.description is KEEP else changes.description,
        priority=task.priority if changes.priority is KEEP else changes.priority,
        categories=task.categories if changes.categories is KEEP else changes.categories,
        # an alarm is relative to the due date, and the codec refuses one without it
        alarm=task.alarm if changes.alarm is KEEP or task.due is None else changes.alarm,
    )
    if changes.assignee is not KEEP:
        # a member who is gone leaves the assignee as it is
        with suppress(UnknownMember):
            updated = assign(updated, changes.assignee, members)
    return updated


class TaskActions:
    """``Actions`` that writes tasks."""

    def __init__(self, *, writer: TaskWriter, reader: TaskReader, definitions: Definitions, timezone: ZoneInfo):
        self._follow_ups = FollowUps(writer)
        self._reader = reader
        self._definitions = definitions
        self._timezone = timezone

    async def writes(self, action: Action, position: int, completion: Completion) -> Sequence[Write]:
        match action:
            case CreateAction():
                uid = _derived_uid(position, completion)
                name = f'the create of task {uid!r} after task {completion.instance.uid!r}'
                return (Write(name, partial(self._create, action, uid, completion)),)
            case UpdateAction():
                return await self._updates(action, completion)

    def deletes(self, instance: Task) -> Sequence[Write]:
        return tuple(
            Write(
                f'the delete of task {task.uid!r} after task {instance.uid!r}',
                partial(self._delete, task.list_id, task.uid),
            )
            for task in self._reader.tasks()
            if task.prev_uid == instance.uid and self._follow_ups.completion_if_untouched(task) is not None
        )

    async def _updates(self, action: UpdateAction, completion: Completion) -> Sequence[Write]:
        """A write for each instance of the template that is open now."""
        template_id = action.template_id
        if await self._definitions.template(template_id) is None:
            _log.warning('there is no template %r to update after task %r', template_id, completion.instance.uid)
            return ()
        members = await self._definitions.members()
        change = partial(_updated, changes=action.changes, members=members)
        return tuple(
            Write(
                f'the update of task {task.uid!r} after task {completion.instance.uid!r}',
                partial(self._change_instance, task.list_id, task.uid, template_id, change),
            )
            for task in self._reader.tasks()
            if _is_open_instance(task, template_id)
        )

    async def _change_instance(
        self, list_id: ListId, uid: TaskUid, template_id: TemplateId, change: Callable[[Task], Task]
    ):
        """Make ``change`` to the open instance of the template that was in ``list_id``, wherever it is now."""
        held = [task for task in self._reader.tasks() if task.uid == uid]
        if not held:
            return
        # its own list if that still holds the UID, else another
        found = next((task for task in held if task.list_id == list_id), held[0])

        def if_open_instance(task: Task) -> Task:
            # it may have been finished, or taken off the template, since the write was asked for
            return change(task) if _is_open_instance(task, template_id) else task

        try:
            await self._follow_ups.change(found.list_id, uid, if_open_instance)
        except NotFound as error:
            # It left the list during the write. A later try looks it up again.
            raise Conflict(str(error)) from error

    async def _create(self, action: CreateAction, uid: TaskUid, completion: Completion):
        """Create the follow-up, unless its UID is held. Everything is read again on each try."""
        if any(task.uid == uid for task in self._reader.tasks()):
            return
        template = await self._definitions.template(action.template_id)
        if template is None:
            raise NotFound(f'there is no template {action.template_id!r}')
        members = await self._definitions.members()
        list_id = template.list_id if action.list_id is None else action.list_id
        task = new_instance(
            template,
            uid=uid,
            list_id=list_id,
            due=self._due(action, template, completion),
            assignee=next_assignee(action.assignee, completion.instance.assignee, members),
            prev_uid=completion.instance.uid,
        )
        try:
            await self._follow_ups.create(task, completion)
        except Conflict:
            # The store raises this for a 404 too, so the task may well not exist.
            _log.warning('the server refused to create task %r in list %r: the follow-up may be missing', uid, list_id)

    async def _delete(self, list_id: ListId, uid: TaskUid):
        """Delete the follow-up, if it is untouched and its completion is gone. Everything is read again on each try."""
        tasks = self._reader.tasks()
        task = next((task for task in tasks if (task.list_id, task.uid) == (list_id, uid)), None)
        if task is None:
            return
        completion = self._follow_ups.completion_if_untouched(task)
        # Completed again with the same time, its trigger finds the UID held: this is the only follow-up.
        if completion is None or completion.holds_in(tasks):
            return
        try:
            await self._follow_ups.delete(task)
        except Conflict, NotFound:
            _log.info('task %r was changed or deleted elsewhere, so it is left alone', uid)

    def _due(self, action: CreateAction, template: Template, completion: Completion) -> DueDate | None:
        instance = completion.instance
        match action.due:
            case ScheduleDue():
                previous_due = instance.due if instance.template_id == template.id else None
                return next_due(
                    template.schedule, completed=completion.at, previous_due=previous_due, timezone=self._timezone
                )
            case OffsetDue(offset=offset):
                return offset_due(offset, completed=completion.at, timezone=self._timezone)
