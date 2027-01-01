"""New instances of templates, when they are due, and what they copy from their template."""

from collections.abc import Collection
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from calcify.model.assignment import assignee_in_turn
from calcify.model.ports import UnwritableTask
from calcify.model.schedules import Occurrence, due_of, next_occurrence, offset_due
from calcify.model.tasks import Alarm, DueDate, ListId, Member, MemberId, Task, TaskUid
from calcify.model.templates import KEEP, CreateAction, DueRule, InstanceChanges, OffsetDue, ScheduleDue, Template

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


type CopiedField = Literal['summary', 'description', 'priority', 'categories', 'alarm']
"""The name of a field of ``Copied``."""


def changed_fields(before: Copied, after: Copied) -> frozenset[CopiedField]:
    differs: dict[CopiedField, bool] = {
        'summary': before.summary != after.summary,
        'description': before.description != after.description,
        'priority': before.priority != after.priority,
        'categories': before.categories != after.categories,
        'alarm': before.alarm != after.alarm,
    }
    return frozenset(name for name, differ in differs.items() if differ)


def changes_of(values: Copied, names: Collection[CopiedField]) -> InstanceChanges:
    """The changes that set the fields ``names``, and no others, to those of ``values``."""
    return InstanceChanges(
        summary=values.summary if 'summary' in names else KEEP,
        description=values.description if 'description' in names else KEEP,
        priority=values.priority if 'priority' in names else KEEP,
        categories=values.categories if 'categories' in names else KEEP,
        alarm=values.alarm if 'alarm' in names else KEEP,
    )


def with_copied(task: Task, values: Copied) -> Task:
    """``task`` with ``values``."""
    return replace(
        task,
        summary=values.summary,
        description=values.description,
        priority=values.priority,
        categories=values.categories,
        # an alarm is relative to the due date, and the codec refuses one without it
        alarm=None if task.due is None else values.alarm,
    )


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


def scheduled_occurrence(
    template: Template, previous: Task, *, at: datetime, previous_rule: DueRule, timezone: ZoneInfo
) -> Occurrence | None:
    """The occurrence of an instance of ``template`` by its schedule and due rule, if it follows ``previous`` at ``at``.

    ``previous_rule`` is the due rule that ``previous`` was made by, if it is an instance of ``template``.

    ``None`` and ``OverflowError`` as for ``next_occurrence``.
    """
    previous_due = previous.due if previous.template_id == template.id else None
    return next_occurrence(
        template.schedule,
        template.due_rule,
        finished=at,
        previous_due=previous_due,
        previous_rule=previous_rule,
        timezone=timezone,
    )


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

    ``tasks`` is the local copy, which says whose turn it is. Raises ``OverflowError`` as ``next_occurrence`` and
    ``offset_due`` do.
    """
    match action.due:
        case ScheduleDue():
            due = due_of(
                scheduled_occurrence(template, previous, at=at, previous_rule=template.due_rule, timezone=timezone)
            )
        case OffsetDue(offset=offset):
            due = offset_due(offset, completed=at, timezone=timezone)
    return _following(previous, action, template, members, tasks, uid=uid, due=due)


def _following(
    previous: Task,
    action: CreateAction,
    template: Template,
    members: Collection[Member],
    tasks: Collection[Task],
    *,
    uid: TaskUid,
    due: DueDate | None,
) -> Task:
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


def action_after_skip(instance: Task, template: Template) -> CreateAction | None:
    """The action that makes the next instance when ``instance``, one of ``template``, is skipped.

    ``None`` if ``instance`` is one-time or the template does not create itself.
    """
    if instance.one_time:
        return None
    return next(
        (
            action
            for action in template.on_completed
            if isinstance(action, CreateAction) and action.template_id == template.id
        ),
        None,
    )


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

    ``None`` if ``action_after_skip`` gives none. Raises ``UnwritableTask`` if the due date is past the last year, or
    as ``next_occurrence`` does.
    """
    action = action_after_skip(instance, template)
    if action is None:
        return None
    uid = skip_uid(instance.uid)
    past_the_last_year = f'the instance after task {instance.uid!r} would be due past the year 9999'
    try:
        match action.due:
            case ScheduleDue():
                occurrence = scheduled_occurrence(
                    template, instance, at=skipped, previous_rule=template.due_rule, timezone=timezone
                )
                # only a pattern with no point left refuses the skip, as `no_deadline` also has no due date
                if occurrence is None:
                    raise UnwritableTask(past_the_last_year)
                due = occurrence.due
            case OffsetDue(offset=offset):
                due = offset_due(offset, completed=skipped, timezone=timezone)
        return _following(instance, action, template, members, tasks, uid=uid, due=due)
    except OverflowError as error:
        raise UnwritableTask(past_the_last_year) from error
