"""What an update to a task means to the reactor."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from calcify.model.changes import TaskUpdated
from calcify.model.tasks import Task, TaskStatus
from calcify.reactor import Completed, Reopened, what_happened

NOON = datetime(2026, 12, 30, 12, tzinfo=UTC)

OPEN = Task('chores', 'bins', '"1"', 'Bins out', template_id='bins-out')
DONE = replace(OPEN, status=TaskStatus.COMPLETED, completed=NOON)
CANCELLED = replace(OPEN, status=TaskStatus.CANCELLED)


@pytest.mark.parametrize('before', [OPEN, CANCELLED], ids=['open', 'cancelled'])
def test_a_task_that_becomes_completed_was_completed(before: Task):
    assert what_happened(TaskUpdated(before, DONE)) == Completed(DONE, 'bins-out')


def test_a_completed_task_that_becomes_open_was_reopened():
    assert what_happened(TaskUpdated(DONE, OPEN)) == Reopened(OPEN, 'bins-out')


@pytest.mark.parametrize(
    'before, after',
    [
        (OPEN, replace(OPEN, summary='Bins')),
        (DONE, replace(DONE, summary='Bins')),
        (DONE, replace(DONE, completed=NOON + timedelta(hours=1))),
        (OPEN, CANCELLED),
        (DONE, CANCELLED),
    ],
    ids=['open edited', 'completed edited', 'completion time edited', 'cancelled', 'completed then cancelled'],
)
def test_other_updates_are_neither(before: Task, after: Task):
    assert what_happened(TaskUpdated(before, after)) is None


@pytest.mark.parametrize(
    'before, after',
    [(OPEN, DONE), (CANCELLED, DONE), (DONE, OPEN)],
    ids=['open to completed', 'cancelled to completed', 'completed to open'],
)
def test_a_task_that_names_no_template_after_the_change_is_neither(before: Task, after: Task):
    assert what_happened(TaskUpdated(before, replace(after, template_id=None))) is None


@pytest.mark.parametrize(
    'before, after',
    [(OPEN, DONE), (CANCELLED, DONE), (DONE, OPEN)],
    ids=['open to completed', 'cancelled to completed', 'completed to open'],
)
def test_a_task_that_is_one_time_after_the_change_is_neither(before: Task, after: Task):
    assert what_happened(TaskUpdated(before, replace(after, one_time=True))) is None


def test_a_task_that_is_no_longer_one_time_after_the_change_was_completed():
    assert what_happened(TaskUpdated(replace(OPEN, one_time=True), DONE)) == Completed(DONE, 'bins-out')
