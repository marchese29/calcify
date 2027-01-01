"""Who a task may be assigned to, and who an instance goes to (design doc sections 6.3 and 6.6)."""

from collections.abc import Collection
from dataclasses import replace

from calcify.model.tasks import Member, MemberId, Task, TaskUid
from calcify.model.templates import AssigneeRule, FixedAssignee, NoAssignee, RotationAssignee, Template
from calcify.model.turns import newest_instance, newest_of, oldest_first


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


def dealt_assignee(
    template: Template, instance: Task, tasks: Collection[Task], members: Collection[Member]
) -> MemberId | None:
    """Who the open ``instance`` of ``template`` goes to when the turns are dealt out again over the open ones.

    ``tasks`` holds it. No open task's assignee is read, so the answer is the same whichever have been written.
    A UID held in two lists takes one turn.
    """
    ordinary = [task for task in tasks if task.template_id == template.id and not task.one_time]
    finished = [task for task in ordinary if not task.is_open]
    previous = newest_of(finished, tasks, just_finished=None).assignee if finished else None
    dealt: dict[TaskUid, MemberId | None] = {}
    for task in oldest_first([task for task in ordinary if task.is_open], tasks):
        if task.uid not in dealt:
            previous = dealt[task.uid] = next_assignee(template.assignee, previous, members)
    if not instance.one_time:
        return dealt[instance.uid]
    # as `assignee_in_turn` would give it once the open ones are written
    newest = newest_instance(tasks, template.id, just_finished=None)
    previous = None if newest is None else dealt.get(newest.uid, newest.assignee)
    return next_assignee(template.assignee, previous, members)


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
