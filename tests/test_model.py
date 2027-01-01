from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from calcify import codec
from calcify.model.changes import ListAdded, ListRemoved, ListUpdated
from calcify.model.config import CalDavConfig, Config, OidcConfig
from calcify.model.duration import CalendarDuration
from calcify.model.ports import Conflict, NotFound, UnwritableTask, WrongStatus
from calcify.model.tasks import Task, TaskList, TaskStatus
from calcify.model.templates import DueWindow, InvalidSchedule


@pytest.mark.parametrize(
    ('status', 'is_open'),
    [(TaskStatus.NEEDS_ACTION, True), (TaskStatus.COMPLETED, False), (TaskStatus.CANCELLED, False)],
)
def test_task_is_open_only_while_it_needs_action(status: TaskStatus, is_open: bool):
    task = Task(list_id='home', uid='abc-123', etag='"etag-1"', summary='Take out the bins', status=status)

    assert task.is_open is is_open


DONE_AT, MODIFIED = datetime(2027, 1, 3, tzinfo=UTC), datetime(2027, 1, 4, tzinfo=UTC)


@pytest.mark.parametrize(
    ('status', 'completed', 'modified', 'finished_at'),
    [
        (TaskStatus.NEEDS_ACTION, None, MODIFIED, None),
        (TaskStatus.NEEDS_ACTION, DONE_AT, MODIFIED, None),
        (TaskStatus.COMPLETED, DONE_AT, MODIFIED, DONE_AT),
        (TaskStatus.COMPLETED, None, MODIFIED, MODIFIED),
        (TaskStatus.CANCELLED, None, MODIFIED, MODIFIED),
        (TaskStatus.CANCELLED, DONE_AT, MODIFIED, MODIFIED),
        (TaskStatus.COMPLETED, None, None, None),
        (TaskStatus.CANCELLED, DONE_AT, None, None),
    ],
)
def test_when_a_task_finished(
    status: TaskStatus, completed: datetime | None, modified: datetime | None, finished_at: datetime | None
):
    task = Task(
        list_id='home',
        uid='abc-123',
        etag='"etag-1"',
        summary='Take out the bins',
        status=status,
        completed=completed,
        modified=modified,
    )

    assert task.finished_at == finished_at


@pytest.mark.parametrize(
    'length',
    [
        CalendarDuration(),
        CalendarDuration(days=-1),
        CalendarDuration(seconds=3600),
        CalendarDuration(1, 3600),
        CalendarDuration(days=36526),
    ],
    ids=['zero', 'negative', 'hours', 'a day and an hour', 'over a century'],
)
def test_a_due_window_is_whole_days_from_one_to_36525(length: CalendarDuration):
    with pytest.raises(InvalidSchedule):
        DueWindow(length)


@pytest.mark.parametrize('days', [1, 36525], ids=['a day', 'a century'])
def test_a_due_window_takes_the_ends_of_its_range(days: int):
    assert DueWindow(CalendarDuration(days=days)).length == CalendarDuration(days=days)


def test_a_list_change_holds_its_lists():
    home, house = TaskList('home', 'Home'), TaskList('home', 'House')

    assert ListAdded(home).list == home
    assert ListRemoved(home).list == home
    assert (ListUpdated(home, house).before, ListUpdated(home, house).after) == (home, house)


@pytest.mark.parametrize('error', [Conflict, NotFound, WrongStatus, UnwritableTask])
def test_a_write_refusal_carries_its_message(error: type[Exception]):
    assert str(error('abc-123')) == 'abc-123'


def test_an_unwritable_task_is_a_value_error_the_codec_still_exports():
    assert issubclass(UnwritableTask, ValueError)
    assert codec.UnwritableTask is UnwritableTask


def test_config_defaults_and_keeps_secrets_out_of_repr():
    caldav = CalDavConfig(url='https://dav.example/', username='household', password='caldav-secret')
    oidc = OidcConfig(issuer='https://id.example', client_id='calcify', client_secret='oidc-secret')
    config = Config(
        database=Path('calcify.db'),
        public_url='https://calcify.example',
        timezone=ZoneInfo('America/Los_Angeles'),
        caldav=caldav,
        oidc=oidc,
    )

    for shown in (repr(config), repr(caldav), repr(oidc)):
        assert 'caldav-secret' not in shown
        assert 'oidc-secret' not in shown
    assert caldav.exclude_lists == ()
    assert caldav.only_lists == ()
    assert caldav.poll_interval_seconds == 45
    assert caldav.jmap_url is None
