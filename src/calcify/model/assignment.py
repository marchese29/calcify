"""Who a task may be assigned to (design doc section 6.3)."""

from collections.abc import Collection
from dataclasses import replace

from calcify.model.tasks import Member, MemberId, Task


class UnknownMember(ValueError):
    """The assignee is not a current member."""


def assign(task: Task, assignee: MemberId | None, members: Collection[Member]) -> Task:
    """``task`` assigned to ``assignee``, or unassigned for ``None``.

    Only the new assignee is checked, so an assigned task can be taken over, even from an unknown member.
    """
    if assignee is not None and all(member.id != assignee for member in members):
        raise UnknownMember(f'not a current member: {assignee!r}')
    return replace(task, assignee=assignee)
