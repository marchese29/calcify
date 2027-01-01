"""What a completed trigger's actions and a template edit write, and what un-completing deletes.

Design doc sections 5.3, 5.6, 6.6 and 6.7.
"""

import logging
from collections.abc import Callable, Collection, Sequence
from contextlib import suppress
from dataclasses import replace
from datetime import UTC, date, datetime
from functools import partial
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from calcify.model.assignment import UnknownMember, assign
from calcify.model.changes import TemplateUpdated
from calcify.model.first_dates import saved_first_date
from calcify.model.instances import (
    CopiedField,
    changed_fields,
    changes_of,
    copied,
    instance_after,
    scheduled_occurrence,
)
from calcify.model.kept_etags import KeptETags
from calcify.model.ports import Conflict, Definitions, FirstDates, NotFound, TaskReader, TaskWriter
from calcify.model.schedules import due_of, first_occurrence, followed, started
from calcify.model.tasks import DueDate, ListId, Member, Task, TaskStatus, TaskUid, TemplateId
from calcify.model.templates import KEEP, Action, CreateAction, InstanceChanges, Schedule, Template, UpdateAction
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


def _with_due(task: Task, due: DueDate | None, template: Template) -> Task:
    """``task`` due at ``due``, with the alarm that comes or goes with a due date."""
    # an alarm is relative to the due date, and the codec refuses one without it
    if due is None:
        return replace(task, due=None, alarm=None)
    # a due date that only moves leaves the alarm, also another client's
    return replace(task, due=due, alarm=template.alarm if task.due is None else task.alarm)


class TaskActions:
    """``Actions`` that writes tasks."""

    def __init__(
        self,
        *,
        writer: TaskWriter,
        reader: TaskReader,
        definitions: Definitions,
        first_dates: FirstDates,
        timezone: ZoneInfo,
        now: Callable[[], datetime],
        kept_etags: KeptETags,
    ):
        self._follow_ups = FollowUps(writer, kept_etags)
        self._reader = reader
        self._definitions = definitions
        self._first_dates = first_dates
        self._timezone = timezone
        self._now = now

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

    def rewrites(self, edit: TemplateUpdated) -> Sequence[Write]:
        """A write for each instance of the edited template that is open now, if the edit reaches them.

        The one-time instances come last, so that the others have set the first date of a schedule without one.
        """
        before, after = edit.before, edit.after
        fields = changed_fields(copied(before), copied(after))
        schedule = before.schedule != after.schedule
        if not after.apply_edits_to_open_instances or not (fields or schedule):
            return ()
        return tuple(
            Write(
                f'the rewrite of task {task.uid!r} after an edit of template {after.id!r}',
                partial(self._rewrite, task.list_id, task.uid, after.id, fields=fields, schedule=schedule),
            )
            for task in sorted(self._reader.tasks(), key=lambda task: task.one_time)
            if _is_open_instance(task, after.id)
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

    async def _template(self, template_id: TemplateId) -> Template:
        """The template ``template_id``. Raises ``NotFound`` if there is none."""
        template = await self._definitions.template(template_id)
        if template is None:
            raise NotFound(f'there is no template {template_id!r}')
        return template

    async def _save_first_date(self, template: Template, dated: Callable[[Schedule], Schedule]) -> Template:
        """As ``saved_first_date``, but raises ``NotFound`` if the template is gone."""
        saved = await saved_first_date(template, dated, self._first_dates)
        if saved is None:
            raise NotFound(f'there is no template {template.id!r}')
        return saved

    async def _change_instance(
        self, list_id: ListId, uid: TaskUid, template_id: TemplateId, change: Callable[[Task], Task]
    ):
        """Make ``change`` to the open instance of the template that was in ``list_id``, wherever it is now."""
        found = self._held(list_id, uid)
        if found is None:
            return

        def if_open_instance(task: Task) -> Task:
            # it may have been finished, or taken off the template, since the write was asked for
            return change(task) if _is_open_instance(task, template_id) else task

        try:
            await self._follow_ups.change(found.list_id, uid, if_open_instance)
        except NotFound as error:
            # It left the list during the write. A later try looks it up again.
            raise Conflict(str(error)) from error

    def _held(self, list_id: ListId, uid: TaskUid) -> Task | None:
        """The task ``uid``, from ``list_id`` if that still holds it, else from another list."""
        held = [task for task in self._reader.tasks() if task.uid == uid]
        return next((task for task in held if task.list_id == list_id), held[0] if held else None)

    async def _rewrite(
        self,
        list_id: ListId,
        uid: TaskUid,
        template_id: TemplateId,
        *,
        fields: frozenset[CopiedField],
        schedule: bool,
    ):
        """Give an open instance what an edit changed, as its template is now on each try."""
        template = await self._template(template_id)
        if schedule and template.apply_edits_to_open_instances:
            task = self._held(list_id, uid)
            # a one-time instance never gives the chore its first date
            if task is not None and _is_open_instance(task, template_id) and not task.one_time:
                template = await self._save_first_date(template, self._dated_for(task))
        # these values may come from an edit made after it was turned off
        if not template.apply_edits_to_open_instances:
            return

        def rewritten(task: Task) -> Task:
            if schedule:
                task = _with_due(task, self._due_again(task, template), template)
            # no members, as these changes leave the assignee
            return _updated(task, changes_of(copied(template), fields), members=())

        await self._change_instance(list_id, uid, template_id, rewritten)

    async def _create(self, action: CreateAction, uid: TaskUid, completion: Completion):
        """Create the follow-up, unless its UID is held. Everything is read again on each try."""
        if any(task.uid == uid for task in self._reader.tasks()):
            return
        template = await self._template(action.template_id)
        # Saved before the create, so that a later try counts from the same date.
        day = completion.at.astimezone(self._timezone).date()
        template = await self._save_first_date(template, partial(followed, day=day))
        members = await self._definitions.members()
        task = instance_after(
            completion.instance,
            action,
            template,
            members,
            self._reader.tasks(),
            uid=uid,
            at=completion.at,
            timezone=self._timezone,
        )
        try:
            await self._follow_ups.create(task, completion)
        except Conflict:
            # The store raises this for a 404 too, so the task may well not exist.
            _log.warning(
                'the server refused to create task %r in list %r: the follow-up may be missing', uid, task.list_id
            )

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

    def _due_again(self, task: Task, template: Template) -> DueDate | None:
        """When an open instance is due by its template's schedule and due rule as they now are."""
        if (finished := self._finished_before(task)) is not None:
            previous, at = finished
            return due_of(scheduled_occurrence(template, previous, at=at, timezone=self._timezone))
        today = self._today()
        return due_of(first_occurrence(template.schedule, template.due_rule, today=today, timezone=self._timezone))

    def _dated_for(self, task: Task) -> Callable[[Schedule], Schedule]:
        """How the open instance ``task`` gives a schedule its first date: as a follow-up, or else as a start."""
        if (finished := self._finished_before(task)) is not None:
            return partial(followed, day=finished[1].astimezone(self._timezone).date())
        return partial(started, today=self._today())

    def _today(self) -> date:
        return self._now().astimezone(self._timezone).date()

    def _finished_before(self, task: Task) -> tuple[Task, datetime] | None:
        """The finished task that ``task`` follows, if it is held, and when it was finished."""
        for previous in self._reader.tasks():
            if previous.uid != task.prev_uid:
                continue
            match previous.status:
                case TaskStatus.COMPLETED:
                    at = previous.completed
                case TaskStatus.CANCELLED:
                    # the time of a skip is not recorded, so the time of this try stands for it
                    at = self._now()
                case _:
                    at = None
            if at is not None:
                return previous, at
        return None
