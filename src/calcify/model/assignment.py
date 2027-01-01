"""Who a task may be assigned to, and who a new instance goes to (design doc section 6.3)."""

from collections.abc import Collection
from dataclasses import replace

from calcify.model.tasks import Member, MemberId, Task
from calcify.model.templates import AssigneeRule, FixedAssignee, NoAssignee, RotationAssignee, Template
from calcify.model.turns import newest_instance


class UnknownMember(ValueError):
    """The assignee is not a current member."""


def assign(task: Task, assignee: MemberId | None, members: Collection[Member]) -> Task:
    """``task`` assigned to ``assignee``, or unassigned for ``None``.

    Only the new assignee is checked, so an assigned task can be taken over, even from an unknown member.
    """
    if assignee is not None and all(member.id != assignee for member in members):
        raise UnknownMember(f'not a current member: {assignee!r}')
    return replace(task, assignee=assignee)


def assignee_in_turn(
    template: Template, tasks: Collection[Task], members: Collection[Member], *, just_finished: Task | None
) -> MemberId | None:
    """Who a new instance of ``template`` goes to, by its rule and who has its newest instance in ``tasks``."""
    newest = newest_instance(tasks, template.id, just_finished=just_finished)
    return next_assignee(template.assignee, None if newest is None else newest.assignee, members)


def next_assignee(rule: AssigneeRule, previous: MemberId | None, members: Collection[Member]) -> MemberId | None:
    """Who the instance that follows one assigned to ``previous`` goes to. Never anyone but a current member."""
    current = {member.id for member in members}
    match rule:
        case FixedAssignee(member=member):
            return member if member in current else None
        case RotationAssignee(members=rotation):
            # over the rotation as written, so that the turn after a member who is gone stays where it was
            start = rotation.index(previous) + 1 if previous in rotation else 0
            return next((member for member in (*rotation[start:], *rotation[:start]) if member in current), None)
        case NoAssignee():
            return None
