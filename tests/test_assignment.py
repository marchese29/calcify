from collections.abc import Collection
from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from calcify.model.assignment import UnknownMember, assign, assignee_in_turn, dealt_assignee, next_assignee
from calcify.model.duration import CalendarDuration
from calcify.model.tasks import Alarm, Member, Task, TaskStatus
from calcify.model.templates import (
    AssigneeRule,
    FixedAssignee,
    NoAssignee,
    NoDeadline,
    NoSchedule,
    RotationAssignee,
    Template,
)

DANA = Member('dana', 'Dana B')
SAM = Member('sam', 'Sam C')
MEMBERS = (DANA, SAM)

UNASSIGNED = Task(list_id='home', uid='abc-123', etag='"etag-1"', summary='Take out the bins')


def test_assigns_an_unassigned_task_to_a_member():
    assert assign(UNASSIGNED, 'dana', MEMBERS).assignee == 'dana'


def test_replaces_only_the_assignee():
    task = Task(
        list_id='home',
        uid='abc-123',
        etag='"etag-1"',
        summary='Take out the bins',
        description='Both of them',
        due=date(2026, 12, 30),
        start=date(2026, 12, 29),
        status=TaskStatus.COMPLETED,
        completed=datetime(2026, 12, 29, 18, 0, tzinfo=UTC),
        priority=1,
        categories=('chores',),
        alarm=Alarm(CalendarDuration(days=1)),
        template_id='bins',
        prev_uid='abc-122',
        assignee='dana',
    )

    assert assign(task, 'sam', MEMBERS) == replace(task, assignee='sam')


@pytest.mark.parametrize('current', ['dana', 'gone'])
def test_unassigns_whoever_has_the_task(current: str):
    assert assign(replace(UNASSIGNED, assignee=current), None, MEMBERS) == UNASSIGNED


@pytest.mark.parametrize('current', ['dana', 'gone'])
def test_takes_over_a_task_from_whoever_has_it(current: str):
    assert assign(replace(UNASSIGNED, assignee=current), 'sam', MEMBERS).assignee == 'sam'


def test_assigning_the_current_assignee_changes_nothing():
    task = replace(UNASSIGNED, assignee='dana')

    assert assign(task, 'dana', MEMBERS) == task


@pytest.mark.parametrize(
    ('current', 'assignee'),
    [
        pytest.param(None, 'gone', id='no such member'),
        pytest.param('gone', 'gone', id='already on the task'),
        pytest.param(None, 'Dana B', id='a name'),
        pytest.param(None, 'Dana', id='part of a name, in another case'),
    ],
)
def test_refuses_an_id_no_member_has(current: str | None, assignee: str):
    with pytest.raises(UnknownMember, match=assignee):
        assign(replace(UNASSIGNED, assignee=current), assignee, MEMBERS)


def test_an_unknown_member_is_a_value_error():
    assert issubclass(UnknownMember, ValueError)


def test_with_no_members_nobody_can_be_assigned():
    with pytest.raises(UnknownMember, match='dana'):
        assign(UNASSIGNED, 'dana', ())


def test_with_no_members_a_task_can_still_be_unassigned():
    assert assign(replace(UNASSIGNED, assignee='dana'), None, ()) == UNASSIGNED


@pytest.mark.parametrize('status', [TaskStatus.COMPLETED, TaskStatus.CANCELLED])
def test_assigns_a_finished_task_like_an_open_one(status: TaskStatus):
    assert assign(replace(UNASSIGNED, status=status), 'dana', MEMBERS).assignee == 'dana'


@pytest.mark.parametrize('members', [MEMBERS, list(MEMBERS), frozenset(MEMBERS)], ids=['tuple', 'list', 'frozenset'])
def test_accepts_any_collection_of_members(members: Collection[Member]):
    assert assign(UNASSIGNED, 'sam', members).assignee == 'sam'


ABC = RotationAssignee(('a', 'b', 'c'))


@pytest.mark.parametrize(
    ('rule', 'previous', 'current', 'expected'),
    [
        pytest.param(FixedAssignee('a'), 'b', 'abc', 'a', id='fixed'),
        pytest.param(FixedAssignee('a'), 'b', 'bc', None, id='fixed, gone'),
        pytest.param(NoAssignee(), 'a', 'abc', None, id='nobody'),
        pytest.param(ABC, 'a', 'abc', 'b', id='after A'),
        pytest.param(ABC, 'c', 'abc', 'a', id='after C, wrapping'),
        pytest.param(ABC, None, 'abc', 'a', id='after nobody'),
        pytest.param(ABC, 'd', 'abcd', 'a', id='after a member not in the rotation'),
        pytest.param(ABC, 'a', 'ac', 'c', id='after A, B gone'),
        pytest.param(ABC, 'b', 'ac', 'c', id='after B, who is gone'),
        pytest.param(ABC, None, 'bc', 'b', id='after nobody, A gone'),
        pytest.param(RotationAssignee(('a',)), 'a', 'abc', 'a', id='rotation of one'),
        pytest.param(ABC, 'a', 'd', None, id='nobody left'),
    ],
)
def test_who_the_next_instance_goes_to(rule: AssigneeRule, previous: str | None, current: str, expected: str | None):
    members = tuple(Member(member, member.upper()) for member in current)

    assert next_assignee(rule, previous, members) == expected


ROTATING = Template(
    id='bins',
    summary='Bins out',
    description=None,
    priority=0,
    categories=(),
    alarm=None,
    list_id='home',
    schedule=NoSchedule(),
    due_rule=NoDeadline(),
    assignee=RotationAssignee(('dana', 'sam')),
    on_completed=(),
    apply_edits_to_open_instances=False,
)


@pytest.mark.parametrize(
    ('holders', 'expected'),
    [
        pytest.param((), 'dana', id='no instance'),
        pytest.param(('dana',), 'sam', id='after its holder'),
        pytest.param(('sam', 'dana'), 'sam', id='after the newest'),
    ],
)
def test_the_turn_counts_from_the_newest_instance(holders: tuple[str, ...], expected: str):
    tasks = tuple(
        replace(UNASSIGNED, uid=str(n), template_id='bins', assignee=holder, created=datetime(2027, 1, n, tzinfo=UTC))
        for n, holder in enumerate(holders, start=1)
    )

    assert assignee_in_turn(ROTATING, tasks, MEMBERS, just_finished=None) == expected


def bins(
    day: int, assignee: str | None = None, *, status: TaskStatus = TaskStatus.NEEDS_ACTION, one_time: bool = False
) -> Task:
    """An instance of ``bins`` made on that day of January, with it as its UID."""
    return replace(
        UNASSIGNED,
        uid=str(day),
        template_id='bins',
        assignee=assignee,
        status=status,
        one_time=one_time,
        created=datetime(2027, 1, day, tzinfo=UTC),
    )


DONE = TaskStatus.COMPLETED
SKIPPED = TaskStatus.CANCELLED
REVERSED = replace(ROTATING, assignee=RotationAssignee(('sam', 'dana')))


@pytest.mark.parametrize(
    ('template', 'others', 'instance', 'expected'),
    [
        pytest.param(ROTATING, (bins(1, 'dana', status=DONE),), bins(2), 'sam', id='after the finished one'),
        pytest.param(REVERSED, (bins(1, 'dana', status=DONE),), bins(2), 'sam', id='the rotation turned round'),
        pytest.param(ROTATING, (), bins(2, 'sam'), 'dana', id='none finished'),
        pytest.param(REVERSED, (), bins(2, 'dana'), 'sam', id='none finished, the rotation turned round'),
        pytest.param(
            ROTATING,
            (bins(1, 'sam', status=DONE), bins(2, 'dana', status=SKIPPED)),
            bins(3),
            'sam',
            id='after the newest finished, a skipped one',
        ),
        pytest.param(ROTATING, (bins(2, 'dana'),), bins(3, 'dana'), 'sam', id='after what the older open one is dealt'),
        pytest.param(
            ROTATING, (bins(2, 'sam'),), bins(3, one_time=True), 'sam', id='one-time, after what the open one is dealt'
        ),
        pytest.param(
            ROTATING,
            (bins(1), bins(2, 'sam', status=DONE)),
            bins(3, one_time=True),
            'dana',
            id='one-time, after a finished one newer than the open one',
        ),
        pytest.param(ROTATING, (), bins(3, one_time=True), 'dana', id='one-time alone'),
    ],
)
def test_who_an_open_instance_is_dealt(template: Template, others: tuple[Task, ...], instance: Task, expected: str):
    assert dealt_assignee(template, instance, (*others, instance), MEMBERS) == expected


def test_an_instance_held_in_two_lists_takes_one_turn():
    template = replace(ROTATING, assignee=ABC)
    members = tuple(Member(member, member.upper()) for member in 'abc')
    held = bins(2)
    moved = replace(held, list_id='garden')
    later = replace(bins(3), prev_uid=held.uid)
    one_time = bins(4, one_time=True)
    tasks = (bins(1, 'a', status=DONE), held, moved, later, one_time)

    dealt = [dealt_assignee(template, instance, tasks, members) for instance in (held, moved, later, one_time)]

    assert dealt == ['b', 'b', 'c', 'a']


@pytest.mark.parametrize(
    ('rule', 'expected'),
    [
        pytest.param(RotationAssignee(('dana', 'sam')), 'sam', id='skipped in a rotation'),
        pytest.param(FixedAssignee('dana'), None, id='a fixed one is nobody'),
    ],
)
def test_a_removed_member_is_dealt_nothing(rule: AssigneeRule, expected: str | None):
    template = replace(ROTATING, assignee=rule)
    instance = bins(2, 'dana')

    assert dealt_assignee(template, instance, (instance,), (SAM,)) == expected
