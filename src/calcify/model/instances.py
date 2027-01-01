"""New instances of templates, when they are due, and what they copy from their template."""

from collections.abc import Collection
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from calcify.model.assignment import assignee_in_turn
from calcify.model.ports import UnwritableTask
from calcify.model.schedules import next_due, offset_due
from calcify.model.tasks import Alarm, DueDate, ListId, Member, MemberId, Task, TaskUid
from calcify.model.templates import CalendarSchedule, CreateAction, OffsetDue, ScheduleDue, Template

# Neither this nor the name, the skipped task's UID, may change: a repeated skip would make a second next instance.
_SKIP_NAMESPACE = UUID('1b0216de-2a4e-44e9-bce3-abb0fbd32e2d')


@dataclass(frozen=True, slots=True)
class Copied:
    """What an instance copies from its template."""

    summary: str
    description: str | None
    priority: int
    categories: tuple[str, ...]
    alarm: Alarm | None


def copied(template: Template) -> Copied:
    return Copied(
        summary=template.summary,
        description=template.description,
        priority=template.priority,
        categories=template.categories,
        alarm=template.alarm,
    )


def with_copied(task: Task, values: Copied, *, fields: bool = True) -> Task:
    """``task`` with ``values``, or with only their alarm if not ``fields``."""
    if fields:
        task = replace(
            task,
            summary=values.summary,
            description=values.description,
            priority=values.priority,
            categories=values.categories,
        )
    # an alarm is relative to the due date, and the codec refuses one without it
    return replace(task, alarm=None if task.due is None else values.alarm)


def new_instance(
    template: Template,
    *,
    uid: TaskUid,
    list_id: ListId,
    due: DueDate | None,
    assignee: MemberId | None,
    prev_uid: TaskUid | None,
    one_time: bool = False,
) -> Task:
    """An open instance of ``template``, not yet written."""
    blank = Task(
        list_id=list_id,
        uid=uid,
        etag='',
        summary='',
        due=due,
        template_id=template.id,
        prev_uid=prev_uid,
        assignee=assignee,
        one_time=one_time,
    )
    return with_copied(blank, copied(template))


def scheduled_due(template: Template, previous: Task, *, at: datetime, timezone: ZoneInfo) -> DueDate | None:
    """When an instance of ``template`` is due by its schedule, if it follows ``previous`` at ``at``.

    Raises ``OverflowError`` as ``next_due`` does.
    """
    previous_due = previous.due if previous.template_id == template.id else None
    return next_due(template.schedule, completed=at, previous_due=previous_due, timezone=timezone)


def instance_after(
    previous: Task,
    action: CreateAction,
    template: Template,
    members: Collection[Member],
    tasks: Collection[Task],
    *,
    uid: TaskUid,
    at: datetime,
    timezone: ZoneInfo,
) -> Task:
    """The instance of ``template``, the one ``action`` creates, that follows ``previous`` at ``at``. Not yet written.

    ``tasks`` is the local copy, which says whose turn it is. Raises ``OverflowError`` as ``next_due`` and
    ``offset_due`` do.
    """
    match action.due:
        case ScheduleDue():
            due = scheduled_due(template, previous, at=at, timezone=timezone)
        case OffsetDue(offset=offset):
            due = offset_due(offset, completed=at, timezone=timezone)
    return new_instance(
        template,
        uid=uid,
        list_id=template.list_id if action.list_id is None else action.list_id,
        due=due,
        assignee=assignee_in_turn(template, tasks, members, just_finished=previous),
        prev_uid=previous.uid,
    )


def skip_uid(skipped: TaskUid) -> TaskUid:
    """The UID of the instance that a skip of the task ``skipped`` makes."""
    return str(uuid5(_SKIP_NAMESPACE, skipped))


def next_after_skip(
    instance: Task,
    template: Template,
    members: Collection[Member],
    tasks: Collection[Task],
    *,
    skipped: datetime,
    timezone: ZoneInfo,
) -> Task | None:
    """The instance that follows ``instance``, one of ``template``, when it is skipped at ``skipped``.

    ``None`` if ``instance`` is one-time or the template does not create itself. Raises ``UnwritableTask`` if the due
    date is past the last year.
    """
    if instance.one_time:
        return None
    action = next(
        (
            action
            for action in template.on_completed
            if isinstance(action, CreateAction) and action.template_id == template.id
        ),
        None,
    )
    if action is None:
        return None
    uid = skip_uid(instance.uid)
    past_the_last_year = f'the instance after task {instance.uid!r} would be due past the year 9999'
    try:
        task = instance_after(instance, action, template, members, tasks, uid=uid, at=skipped, timezone=timezone)
    except OverflowError as error:
        raise UnwritableTask(past_the_last_year) from error
    # a calendar schedule gives no due date only when it has no point left
    if task.due is None and isinstance(template.schedule, CalendarSchedule):
        raise UnwritableTask(past_the_last_year)
    return task
