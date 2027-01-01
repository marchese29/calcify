"""What a completed trigger's actions and a template edit write, and what un-completing deletes.

Design doc sections 5.3, 5.6, 6.6 and 6.7.
"""

import logging
from collections import defaultdict
from collections.abc import Callable, Collection, Mapping, Sequence
from contextlib import suppress
from dataclasses import replace
from datetime import UTC, date, datetime
from functools import partial
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from calcify.model.assignment import UnknownMember, assign, dealt_assignee
from calcify.model.changes import TemplateUpdated
from calcify.model.first_dates import first_date_gained, saved_first_date
from calcify.model.instances import (
    changed_fields,
    changes_of,
    copied,
    instance_after,
    scheduled_occurrence,
)
from calcify.model.kept_etags import KeptETags
from calcify.model.ports import Conflict, Definitions, FirstDates, NotFound, TaskReader, TaskWriter, UnwritableTask
from calcify.model.schedules import (
    Occurrence,
    first_occurrence,
    followed,
    occurrence_due_on,
    one_time_occurrence,
    started,
    with_rule,
)
from calcify.model.tasks import DueDate, ListId, Member, Task, TaskUid, TemplateId, start_refusal
from calcify.model.templates import (
    KEEP,
    Action,
    CalendarSchedule,
    CreateAction,
    DueRule,
    InstanceChanges,
    Schedule,
    Template,
    UpdateAction,
)
from calcify.model.turns import oldest_first
from calcify.reactor.follow_ups import FollowUps
from calcify.reactor.reactor import Write
from calcify.reactor.steps import Completion, Rewrite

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


def _with_due(task: Task, due: DueDate | None, template: Template, timezone: ZoneInfo) -> Task:
    """``task`` due at ``due``, with the alarm that comes or goes with a due date, and a start that can stand there."""
    # a due date that stays changes nothing, also beside a start that could not be written
    if due == task.due:
        return task
    # an alarm is relative to the due date, and the codec refuses one without it
    if due is None:
        return replace(task, due=None, alarm=None)
    start = task.start
    if start is not None and start_refusal(start, due, timezone) is not None:
        start = due
    # a due date that only moves leaves the alarm, also another client's
    return replace(task, due=due, start=start, alarm=template.alarm if task.due is None else task.alarm)


def _made_since(task: Task, at: datetime) -> bool:
    """Whether ``task`` was created in the second of ``at`` or later."""
    # `CREATED` is whole seconds
    return task.created is not None and task.created >= at.replace(microsecond=0)


def _waited_occurrence(waiting: Sequence[Rewrite]) -> Occurrence | None:
    """The occurrence that the writes ``waiting`` for an instance would give it: the last one's that has one."""
    return next((one.occurrence for one in reversed(waiting) if one.occurrence is not None), None)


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

    async def rewrites(self, edit: TemplateUpdated, waiting: Sequence[Rewrite]) -> Sequence[Write]:
        """A write for each open instance of the edited template that the edit reaches and changes.

        It takes the place of those in ``waiting`` for its instance, and writes what they would have too.
        """
        before, after = edit.before, edit.after
        fields = changed_fields(copied(before), copied(after))
        redated = before.schedule != after.schedule or before.due_rule != after.due_rule
        reassigned = before.assignee != after.assignee
        if not after.apply_edits_to_open_instances or not (fields or redated or reassigned):
            return ()
        waiting_by_task = self._by_task(after.id, waiting)
        dated = after
        if redated and self._any_worked_out_afresh(edit, waiting_by_task):
            dated = await self._with_first_date(after)
            if dated is None:
                return ()
            # a task may have changed list while the date was saved
            waiting_by_task = self._by_task(after.id, waiting)
        writes: list[Write] = []
        for task in self._reader.tasks():
            if not _is_open_instance(task, after.id):
                continue
            earlier = waiting_by_task.get((task.list_id, task.uid), ())
            waited = _waited_occurrence(earlier)
            again = self._occurrence_again(task, edit, dated, waited)
            # an edit that changes nothing this instance has leaves a write that waits for it alone
            if not fields and again is None and not reassigned:
                continue
            # an edit that gives this instance no date leaves it that of a write that waits
            occurrence = again or waited
            merged = fields.union(*(one.fields for one in earlier))
            reassigns = reassigned or any(one.reassigns for one in earlier)
            rewrite = Rewrite(task.list_id, task.uid, after.id, merged, occurrence, reassigns)
            name = f'the rewrite of task {task.uid!r} after an edit of template {after.id!r}'
            writes.append(Write(name, partial(self._rewrite, rewrite), rewrite=rewrite, replaces=tuple(earlier)))
        return tuple(writes)

    def _by_task(
        self, template_id: TemplateId, waiting: Sequence[Rewrite]
    ) -> Mapping[tuple[ListId, TaskUid], Sequence[Rewrite]]:
        """The ``waiting`` rewrites of the template, in their order, by the task that each would now write."""
        by_task: defaultdict[tuple[ListId, TaskUid], list[Rewrite]] = defaultdict(list)
        for rewrite in waiting:
            if rewrite.template_id == template_id and (task := self._held(rewrite.list_id, rewrite.uid)) is not None:
                by_task[task.list_id, task.uid].append(rewrite)
        return by_task

    async def _with_first_date(self, template: Template) -> Template | None:
        """``template``, with the first date that its open instances count from. ``None`` if it is gone.

        The date is saved, unless the schedule has since been replaced.
        """
        tasks = self._reader.tasks()
        # a one-time instance never gives the chore its first date
        ordinary = [task for task in tasks if _is_open_instance(task, template.id) and not task.one_time]
        for task in oldest_first(ordinary, tasks):
            try:
                schedule = self._dated_for(task)(template.schedule)
            except OverflowError, UnwritableTask:
                continue  # another instance may give one
            if (starts := first_date_gained(template.schedule, schedule)) is None:
                return template
            saved = await self._first_dates.set_first_date(template, starts)
            if saved is None:
                return None
            match saved.schedule:
                # the same schedule, which may have had its date from elsewhere first
                case CalendarSchedule() as held if replace(held, starts=None) == template.schedule:
                    return replace(template, schedule=held)
                case _:
                    return replace(template, schedule=schedule)
        return template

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

    async def _rewrite(self, rewrite: Rewrite):
        """Give an open instance what ``rewrite`` says, with the values its template has on each try."""
        template = await self._template(rewrite.template_id)
        members = await self._definitions.members() if rewrite.reassigns else ()

        def rewritten(task: Task) -> Task:
            if rewrite.occurrence is not None:
                task = _with_due(task, rewrite.occurrence.due, template, self._timezone)
            # no members, as the copied fields leave the assignee
            task = _updated(task, changes_of(copied(template), rewrite.fields), members=())
            if rewrite.reassigns:
                task = replace(task, assignee=dealt_assignee(template, task, self._reader.tasks(), members))
            return task

        await self._change_instance(rewrite.list_id, rewrite.uid, rewrite.template_id, rewritten)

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

    def _occurrence_again(
        self, task: Task, edit: TemplateUpdated, dated: Template, waited: Occurrence | None
    ) -> Occurrence | None:
        """The occurrence that ``edit`` gives the open instance ``task``.

        ``dated`` is the edited template with its first date, and ``waited`` what a write that waits would give.

        ``None`` leaves the due date: the edit says nothing about it, or none can be worked out, which is logged.
        """
        before, after = edit.before, edit.after
        # a new schedule says nothing about a one-time instance
        if before.due_rule == after.due_rule and (before.schedule == after.schedule or task.one_time):
            return None
        try:
            kept = self._kept_occurrence(task, edit, waited)
            if kept is None:
                occurrence = self._occurrence_afresh(task, dated, before.due_rule)
            else:
                occurrence = with_rule(kept, dated.due_rule, self._timezone)
        except OverflowError, UnwritableTask:
            occurrence = None
        if occurrence is None:
            _log.warning('no new due date can be worked out for task %r of template %r', task.uid, after.id)
        return occurrence

    def _kept_occurrence(self, task: Task, edit: TemplateUpdated, waited: Occurrence | None) -> Occurrence | None:
        """The occurrence that the open instance ``task`` keeps through ``edit``, if any.

        ``waited`` is what a write that waits would give. ``None`` means that its date is worked out afresh.

        Raises ``OverflowError`` as ``occurrence_due_on`` does.
        """
        # a one-time instance's date is the day it was made, whatever the schedule
        if edit.before.schedule != edit.after.schedule and not task.one_time:
            return None
        # one made since the edit may be due by the new rule already, so the old window can't be taken off
        if _made_since(task, edit.at):
            return None
        if waited is not None:
            return waited
        if task.due is not None:
            return occurrence_due_on(task.due, edit.before.due_rule, self._timezone)
        return None

    def _any_worked_out_afresh(
        self, edit: TemplateUpdated, waiting_by_task: Mapping[tuple[ListId, TaskUid], Sequence[Rewrite]]
    ) -> bool:
        """Whether ``edit``, of the schedule or due rule, works out an open ordinary instance's schedule date afresh."""
        for task in self._reader.tasks():
            if not _is_open_instance(task, edit.after.id) or task.one_time:
                continue
            waited = _waited_occurrence(waiting_by_task.get((task.list_id, task.uid), ()))
            try:
                if self._kept_occurrence(task, edit, waited) is None:
                    return True
            except OverflowError:
                continue  # it keeps its due date
        return False

    def _occurrence_afresh(self, task: Task, template: Template, previous_rule: DueRule) -> Occurrence | None:
        """The occurrence of ``task`` by ``template``, whatever it was due before.

        ``None``, ``OverflowError`` and ``UnwritableTask`` as for ``next_occurrence``.
        """
        if task.one_time:
            return one_time_occurrence(
                template.schedule, template.due_rule, today=self._made_day(task), timezone=self._timezone
            )
        if (finished := self._finished_before(task)) is not None:
            previous, at = finished
            return scheduled_occurrence(template, previous, at=at, previous_rule=previous_rule, timezone=self._timezone)
        return first_occurrence(
            template.schedule, template.due_rule, today=self._made_day(task), timezone=self._timezone
        )

    def _dated_for(self, task: Task) -> Callable[[Schedule], Schedule]:
        """How the open instance ``task`` gives a schedule its first date: as a follow-up, or else as a start."""
        if (finished := self._finished_before(task)) is not None:
            return partial(followed, day=finished[1].astimezone(self._timezone).date())
        return partial(started, today=self._made_day(task))

    def _made_day(self, task: Task) -> date:
        """The household's day that ``task`` was created on, or today if it does not say."""
        made = self._now() if task.created is None else task.created
        return made.astimezone(self._timezone).date()

    def _finished_before(self, task: Task) -> tuple[Task, datetime] | None:
        """The finished task that ``task`` follows, if it is held, and when it was finished."""
        for previous in self._reader.tasks():
            if previous.uid == task.prev_uid and (at := previous.finished_at) is not None:
                return previous, at
        return None
