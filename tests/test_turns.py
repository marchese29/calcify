"""The order of a template's instances."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import permutations
from zoneinfo import ZoneInfo

import pytest

from calcify.model.tasks import Task, TaskStatus
from calcify.model.turns import newest_instance, oldest_first

LA = ZoneInfo('America/Los_Angeles')
NOON = datetime(2027, 1, 15, 12, tzinfo=UTC)
LATER = NOON + timedelta(seconds=1)


def instance(
    uid: str,
    prev: str | None = None,
    *,
    created: datetime | None = NOON,
    list_id: str = 'home',
    template_id: str | None = 'bins',
    one_time: bool = False,
) -> Task:
    return Task(list_id, uid, '', uid, template_id=template_id, prev_uid=prev, created=created, one_time=one_time)


def newest(*tasks: Task, just_finished: Task | None = None) -> Task | None:
    """The newest instance of ``bins``, which must be the same whatever order the tasks are held in."""
    orders = permutations(tasks) if len(tasks) <= 4 else (tasks, tasks[::-1])
    first, *others = [newest_instance(order, 'bins', just_finished=just_finished) for order in orders]
    assert all(other is first for other in others)
    return first


BOTH_TIMES = pytest.mark.parametrize('created', [NOON, None], ids=['the same time', 'no time'])
"""For instances that tie."""


@pytest.mark.parametrize('status', list(TaskStatus))
def test_the_latest_created_wins_whoever_follows_whom(status: TaskStatus):
    latest = replace(instance('a', created=LATER, list_id='errands'), status=status)
    earlier = instance('z', 'a')

    assert newest(earlier, latest) is latest
    assert newest(earlier, latest, just_finished=earlier) is latest


@pytest.mark.parametrize(
    'other',
    [
        instance('z', created=LATER, template_id='plants'),
        instance('z', created=LATER, template_id=None),
        instance('z', created=LATER, one_time=True),
    ],
    ids=['another template', 'one-off', 'one-time'],
)
def test_what_is_not_an_instance_of_the_chain_never_counts(other: Task):
    held = instance('a')

    assert newest(held, other) is held
    assert newest(other, just_finished=other) is None


def test_a_template_with_no_instance_has_none():
    assert newest() is None


def test_an_instance_with_a_created_is_newer_than_one_without():
    dated = instance('a')

    assert newest(instance('z', created=None), dated) is dated


@pytest.mark.parametrize(
    ('older', 'newer'),
    [((1, 30, 0), (1, 30, 1)), ((1, 45, 0), (1, 15, 1))],
    ids=['the same clock time', 'an earlier clock time'],
)
def test_the_two_passes_of_a_repeated_hour_are_told_apart(older: tuple[int, int, int], newer: tuple[int, int, int]):
    def at(hour: int, minute: int, fold: int) -> datetime:
        return datetime(2027, 11, 7, hour, minute, fold=fold, tzinfo=LA)

    second = instance('a', created=at(*newer))

    assert newest(instance('z', created=at(*older)), second) is second


@BOTH_TIMES
def test_an_instance_that_another_follows_is_not_the_newest(created: datetime | None):
    t1 = instance('z', created=created)
    t2 = instance('a', 'z', created=created)

    assert newest(t1, t2) is t2
    assert newest(t1, t2, just_finished=t2) is t2


@BOTH_TIMES
def test_of_two_that_nothing_links_it_is_the_one_just_finished(created: datetime | None):
    t1 = instance('a', created=created)
    t3 = instance('b', created=created)

    assert newest(t1, t3, just_finished=t1) is t1
    assert newest(t1, t3, just_finished=t3) is t3


def test_the_one_just_finished_is_taken_as_it_is_held():
    held = replace(instance('a'), assignee='sam')
    seen = replace(held, assignee='dan')

    assert newest(held, instance('b'), just_finished=seen) is held


def test_the_one_just_finished_is_found_by_its_list_too():
    here, there = instance('a', list_id='errands'), instance('a', list_id='home')

    assert newest(here, there, just_finished=here) is here


@BOTH_TIMES
def test_a_loop_of_two_ends(created: datetime | None):
    first = instance('a', 'b', created=created)
    second = instance('b', 'a', created=created)

    assert newest(first, second) is second
    assert newest(first, second, just_finished=first) is first


@BOTH_TIMES
def test_an_instance_that_follows_itself_is_not_left_out(created: datetime | None):
    looped = instance('b', 'b', created=created)

    assert newest(looped) is looped
    assert newest(instance('a', created=created), looped) is looped


@BOTH_TIMES
def test_an_instance_outside_a_loop_beats_the_loop(created: datetime | None):
    outside = instance('a', created=created)

    assert newest(instance('b', 'c', created=created), instance('c', 'b', created=created), outside) is outside


@BOTH_TIMES
def test_the_end_of_a_chain_is_the_newest(created: datetime | None):
    t1 = instance('z', created=created)
    t2 = instance('y', 'z', created=created)
    t3 = instance('a', 'y', created=created)

    assert newest(t1, t2, t3) is t3
    assert newest(t1, t2, t3, just_finished=t1) is t3


@pytest.mark.parametrize(
    'links',
    [
        [instance('x', 'z', template_id='plants')],
        [instance('x', 'z', one_time=True)],
        # every task with the UID links, not only the first held
        [instance('x'), instance('x', 'z', list_id='errands', template_id=None)],
    ],
    ids=['another template', 'one-time', 'a UID in two lists'],
)
def test_a_chain_goes_through_any_held_task(links: list[Task]):
    t1 = instance('z')
    t3 = instance('a', 'x')

    assert newest(t1, *links, t3) is t3


def test_with_nothing_else_to_go_by_the_greatest_uid_wins():
    greatest = instance('b')

    assert newest(instance('a'), greatest) is greatest


def test_then_the_greatest_list_id():
    greatest = instance('a', list_id='home')

    assert newest(instance('a', list_id='errands'), greatest) is greatest


def test_a_prev_uid_that_names_no_held_task_links_nothing():
    greatest = instance('b', 'gone')

    assert newest(instance('a', 'gone'), greatest) is greatest


def test_oldest_first_takes_the_newest_of_those_left_in_turn():
    # `a` follows `c` through a finished task that is not asked about, so `c` is older than `a`
    later = instance('b', created=LATER)
    follower = instance('a', 'done')
    followed = instance('c')
    done = instance('done', 'c')
    tasks = (later, follower, followed, done)

    for order in permutations((later, follower, followed)):
        assert oldest_first(order, tasks) == [followed, follower, later]
