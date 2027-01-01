"""Template request bodies as model objects, with the ids they name checked. No I/O."""

from collections.abc import Collection
from dataclasses import dataclass, replace
from typing import assert_never

from calcify.api import schemas
from calcify.model.tasks import Alarm, ListId, MemberId, TemplateId
from calcify.model.templates import (
    KEEP,
    Action,
    ActionDue,
    AfterCompletionSchedule,
    AssigneeRule,
    CalendarSchedule,
    CreateAction,
    DueRule,
    DueWindow,
    FixedAssignee,
    InstanceChanges,
    NoAssignee,
    NoDeadline,
    NoSchedule,
    OffsetDue,
    RotationAssignee,
    SameDay,
    Schedule,
    ScheduleDue,
    Template,
    UpdateAction,
)


class UnknownId(ValueError):
    """A request body or a stored template names a list, member or template that there is none of."""


@dataclass(frozen=True, slots=True)
class KnownIds:
    """The ids a body may name."""

    lists: Collection[ListId]
    members: Collection[MemberId]
    """Current members only."""
    templates: Collection[TemplateId]

    def check_list(self, list_id: ListId) -> ListId:
        return _checked(list_id, self.lists, 'task list')

    def check_member(self, member_id: MemberId) -> MemberId:
        return _checked(member_id, self.members, 'member')

    def check_template(self, template_id: TemplateId) -> TemplateId:
        return _checked(template_id, self.templates, 'template')


def _checked(named: str, known: Collection[str], kind: str) -> str:
    if named not in known:
        raise UnknownId(f'there is no {kind} {named!r}')
    return named


def new_template(template_id: TemplateId, body: schemas.TemplateCreate, known: KnownIds) -> Template:
    """The template ``body`` describes. Raises ``UnknownId`` and ``InvalidSchedule``."""
    return Template(
        id=template_id,
        summary=body.summary,
        description=body.description,
        priority=body.priority,
        categories=tuple(body.categories),
        alarm=_alarm(body.alarm),
        list_id=known.check_list(body.list_id),
        schedule=to_schedule(body.schedule),
        due_rule=to_due_rule(body.due_rule),
        assignee=_assignee(body.assignee, known),
        on_completed=tuple(_action(action, template_id, known) for action in body.on_completed),
        apply_edits_to_open_instances=body.settings.apply_edits_to_open_instances,
    )


def patched_template(template: Template, patch: schemas.TemplatePatch, known: KnownIds) -> Template:
    """``template`` with the fields ``patch`` names changed, and only the ids in those fields checked.

    Raises ``UnknownId`` and ``InvalidSchedule``.
    """
    named = patch.model_fields_set
    settings = patch.settings
    return replace(
        template,
        summary=patch.summary if 'summary' in named else template.summary,
        description=patch.description if 'description' in named else template.description,
        priority=(patch.priority or 0) if 'priority' in named else template.priority,
        categories=tuple(patch.categories or ()) if 'categories' in named else template.categories,
        alarm=_alarm(patch.alarm) if 'alarm' in named else template.alarm,
        list_id=known.check_list(patch.list_id) if 'list_id' in named else template.list_id,
        schedule=to_schedule(patch.schedule) if 'schedule' in named else template.schedule,
        due_rule=to_due_rule(patch.due_rule) if 'due_rule' in named else template.due_rule,
        assignee=_assignee(patch.assignee, known) if 'assignee' in named else template.assignee,
        on_completed=(
            tuple(_action(action, template.id, known) for action in patch.on_completed)
            if 'on_completed' in named
            else template.on_completed
        ),
        # Merged, not replaced: a setting that `settings` leaves out is kept.
        apply_edits_to_open_instances=(
            settings.apply_edits_to_open_instances
            if 'apply_edits_to_open_instances' in settings.model_fields_set
            else template.apply_edits_to_open_instances
        ),
    )


def _alarm(alarm: schemas.Alarm | None) -> Alarm | None:
    return None if alarm is None else Alarm(alarm.before_due)


def to_schedule(schedule: schemas.Schedule) -> Schedule:
    """Raises ``InvalidSchedule``."""
    match schedule:
        case schemas.CalendarSchedule():
            return CalendarSchedule(schedule.pattern, schedule.starts, schedule.time, schedule.weekend)
        case schemas.AfterCompletionSchedule():
            return AfterCompletionSchedule(schedule.interval, schedule.time)
        case schemas.NoSchedule():
            return NoSchedule()
        case _:
            assert_never(schedule)


def to_due_rule(rule: schemas.DueRule) -> DueRule:
    """Raises ``InvalidSchedule``."""
    match rule:
        case schemas.SameDay():
            return SameDay()
        case schemas.DueWindow():
            return DueWindow(rule.length)
        case schemas.NoDeadline():
            return NoDeadline()
        case _:
            assert_never(rule)


def _action(action: schemas.Action, owner: TemplateId, known: KnownIds) -> Action:
    """``owner`` is the template the action is on, which an action that names none means."""
    template_id = owner if action.template_id is None else known.check_template(action.template_id)
    match action:
        case schemas.CreateAction():
            return CreateAction(
                template_id=template_id,
                due=_due(action.due),
                list_id=None if action.list_id is None else known.check_list(action.list_id),
            )
        case schemas.UpdateAction():
            return UpdateAction(template_id, _changes(action.changes, known))
        case _:
            assert_never(action)


def _due(due: schemas.ActionDue) -> ActionDue:
    match due:
        case schemas.ScheduleDue():
            return ScheduleDue()
        case schemas.OffsetDue():
            return OffsetDue(due.offset)
        case _:
            assert_never(due)


def _assignee(rule: schemas.AssigneeRule, known: KnownIds) -> AssigneeRule:
    match rule:
        case schemas.FixedAssignee():
            return FixedAssignee(known.check_member(rule.member))
        case schemas.RotationAssignee():
            return RotationAssignee(tuple(known.check_member(member) for member in rule.members))
        case schemas.NoAssignee():
            return NoAssignee()
        case _:
            assert_never(rule)


def _changes(changes: schemas.InstanceChanges, known: KnownIds) -> InstanceChanges:
    """A field the body leaves out is kept, and ``null`` clears it."""
    named = changes.model_fields_set
    assignee = changes.assignee
    if assignee is not None:
        assignee = known.check_member(assignee)
    return InstanceChanges(
        summary=changes.summary if 'summary' in named else KEEP,
        description=changes.description if 'description' in named else KEEP,
        priority=(changes.priority or 0) if 'priority' in named else KEEP,
        categories=tuple(changes.categories or ()) if 'categories' in named else KEEP,
        alarm=_alarm(changes.alarm) if 'alarm' in named else KEEP,
        assignee=assignee if 'assignee' in named else KEEP,
    )
