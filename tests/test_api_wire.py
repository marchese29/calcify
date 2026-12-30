"""The model as wire shapes, the event each change gives, and the bytes of an event."""

import json
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import pytest

from calcify.api import schemas
from calcify.api.wire import (
    Event,
    ListRemovedEvent,
    ListUpsertedEvent,
    MemberRemovedEvent,
    MemberUpsertedEvent,
    TaskRemovedEvent,
    TaskUpsertedEvent,
    change_event,
    encode,
    snapshot_event,
    wire_list,
    wire_member,
    wire_task,
)
from calcify.model.changes import (
    ListAdded,
    ListChange,
    ListRemoved,
    ListUpdated,
    TaskAdded,
    TaskChange,
    TaskDeleted,
    TaskUpdated,
)
from calcify.model.duration import CalendarDuration
from calcify.model.tasks import Alarm, Member, Task, TaskList, TaskRemovedReason, TaskStatus

UTC_MINUS_5 = timezone(timedelta(hours=-5))

BARE = Task(list_id='home', uid='abc-123', etag='"etag-1"', summary='Take out the bins')
FULL = Task(
    list_id='home',
    uid='abc-123',
    etag='"etag-1"',
    summary='Take out the bins',
    description='Both of them',
    due=datetime(2027, 1, 6, 9, tzinfo=UTC_MINUS_5),
    start=date(2027, 1, 5),
    status=TaskStatus.COMPLETED,
    completed=datetime(2027, 1, 6, 8, 30, tzinfo=UTC_MINUS_5),
    priority=5,
    categories=('outside', 'weekly'),
    alarm=Alarm(CalendarDuration(days=1, seconds=4 * 3600)),
    template_id='bins',
    prev_uid='abc-122',
    assignee='dan',
)


def _data(event: Event) -> dict[str, object]:
    """The JSON a client reads from the event's bytes."""
    return json.loads(encode(event).decode().split('\n')[1].removeprefix('data: '))


def test_a_task_with_every_field_set_keeps_its_values():
    assert _data(TaskUpsertedEvent(wire_task(FULL))) == {
        'list_id': 'home',
        'uid': 'abc-123',
        'etag': '"etag-1"',
        'summary': 'Take out the bins',
        'description': 'Both of them',
        'due': '2027-01-06T09:00:00-05:00',
        'start': '2027-01-05',
        'status': 'COMPLETED',
        'completed': '2027-01-06T08:30:00-05:00',
        'priority': 5,
        'categories': ['outside', 'weekly'],
        'alarm': {'before_due': 'P1DT4H'},
        'template_id': 'bins',
        'prev_uid': 'abc-122',
        'assignee': 'dan',
    }


def test_a_task_with_only_the_required_fields_has_every_field_in_the_json():
    assert _data(TaskUpsertedEvent(wire_task(BARE))) == {
        'list_id': 'home',
        'uid': 'abc-123',
        'etag': '"etag-1"',
        'summary': 'Take out the bins',
        'description': None,
        'due': None,
        'start': None,
        'status': 'NEEDS-ACTION',
        'completed': None,
        'priority': 0,
        'categories': [],
        'alarm': None,
        'template_id': None,
        'prev_uid': None,
        'assignee': None,
    }


@pytest.mark.parametrize(
    ('due', 'shown'),
    [
        (date(2027, 1, 5), '2027-01-05'),
        (datetime(2027, 1, 6, 9, tzinfo=UTC_MINUS_5), '2027-01-06T09:00:00-05:00'),
        (datetime(2027, 1, 6, tzinfo=UTC_MINUS_5), '2027-01-06T00:00:00-05:00'),
    ],
    ids=['all-day', 'timed', 'timed-at-midnight'],
)
def test_a_due_date_stays_a_day_or_a_time_with_its_offset(due: date, shown: str):
    assert _data(TaskUpsertedEvent(wire_task(replace(BARE, due=due))))['due'] == shown


OPEN, COMPLETED, CANCELLED = TaskStatus.NEEDS_ACTION, TaskStatus.COMPLETED, TaskStatus.CANCELLED


def _task(status: TaskStatus, etag: str = '"etag-1"') -> Task:
    return replace(BARE, status=status, etag=etag)


def _updated(before: TaskStatus, after: TaskStatus) -> TaskUpdated:
    return TaskUpdated(_task(before), _task(after, etag='"etag-2"'))


def _upserted(task: Task) -> TaskUpsertedEvent:
    return TaskUpsertedEvent(wire_task(task))


def _removed(reason: TaskRemovedReason) -> TaskRemovedEvent:
    return TaskRemovedEvent(schemas.TaskRemoved(list_id='home', uid='abc-123', reason=reason))


OPEN_AFTER = _upserted(_task(OPEN, etag='"etag-2"'))


@pytest.mark.parametrize(
    ('change', 'event'),
    [
        (TaskAdded(_task(OPEN)), _upserted(_task(OPEN))),
        (TaskAdded(_task(COMPLETED)), None),
        (TaskAdded(_task(CANCELLED)), None),
        (_updated(OPEN, OPEN), OPEN_AFTER),
        (_updated(COMPLETED, OPEN), OPEN_AFTER),
        (_updated(CANCELLED, OPEN), OPEN_AFTER),
        (_updated(OPEN, COMPLETED), _removed(TaskRemovedReason.COMPLETED)),
        (_updated(COMPLETED, COMPLETED), None),
        (_updated(CANCELLED, COMPLETED), None),
        (_updated(OPEN, CANCELLED), _removed(TaskRemovedReason.SKIPPED)),
        (_updated(COMPLETED, CANCELLED), None),
        (_updated(CANCELLED, CANCELLED), None),
        (TaskDeleted(_task(OPEN)), _removed(TaskRemovedReason.DELETED)),
        (TaskDeleted(_task(COMPLETED)), None),
        (TaskDeleted(_task(CANCELLED)), None),
    ],
)
def test_each_change_gives_its_event_or_none(change: TaskChange, event: Event | None):
    assert change_event(change) == event


def test_a_snapshot_holds_the_members_lists_and_tasks():
    event = snapshot_event([Member('dan', 'Dan')], [TaskList('home', 'Home')], [BARE])

    assert encode(event).startswith(b'event: snapshot\n')
    assert _data(event) == {
        'members': [{'id': 'dan', 'name': 'Dan'}],
        'lists': [{'id': 'home', 'name': 'Home'}],
        'templates': [],
        'tasks': [_data(TaskUpsertedEvent(wire_task(BARE)))],
    }


def test_an_empty_snapshot_has_every_key():
    assert _data(snapshot_event([], [], [])) == {'members': [], 'lists': [], 'templates': [], 'tasks': []}


@pytest.mark.parametrize(
    ('event', 'name'),
    [(_upserted(BARE), 'task.upserted'), (_removed(TaskRemovedReason.DELETED), 'task.removed')],
)
def test_a_task_event_is_named_on_its_event_line(event: Event, name: str):
    assert encode(event).startswith(f'event: {name}\n'.encode())


@pytest.mark.parametrize(
    ('event', 'name', 'data'),
    [
        (MemberUpsertedEvent(wire_member(Member('dan', 'Dan'))), 'member.upserted', {'id': 'dan', 'name': 'Dan'}),
        (MemberRemovedEvent(wire_member(Member('dan', 'Dan'))), 'member.removed', {'id': 'dan', 'name': 'Dan'}),
        (ListUpsertedEvent(wire_list(TaskList('home', 'Home'))), 'list.upserted', {'id': 'home', 'name': 'Home'}),
        (ListRemovedEvent(wire_list(TaskList('home', 'Home'))), 'list.removed', {'id': 'home', 'name': 'Home'}),
    ],
)
def test_a_member_or_list_event_has_its_name_and_data(event: Event, name: str, data: dict[str, str]):
    assert encode(event).startswith(f'event: {name}\n'.encode())
    assert _data(event) == data


@pytest.mark.parametrize(
    ('change', 'event'),
    [
        (ListAdded(TaskList('home', 'Home')), ListUpsertedEvent(wire_list(TaskList('home', 'Home')))),
        (
            ListUpdated(TaskList('home', 'Home'), TaskList('home', 'House')),
            ListUpsertedEvent(wire_list(TaskList('home', 'House'))),
        ),
        (ListRemoved(TaskList('home', 'Home')), ListRemovedEvent(wire_list(TaskList('home', 'Home')))),
    ],
)
def test_each_list_change_gives_its_event(change: ListChange, event: Event):
    assert change_event(change) == event


def test_line_breaks_in_text_stay_inside_the_one_data_line():
    text = 'one\ntwo\r\nthree\u2028four \N{WASTEBASKET} data: x'

    encoded = encode(_upserted(replace(BARE, summary=text, description=text)))

    event_line, data_line, *rest = encoded.split(b'\n')
    assert event_line == b'event: task.upserted'
    assert rest == [b'', b'']
    assert b'\r' not in encoded
    data = json.loads(data_line.removeprefix(b'data: '))
    assert (data['summary'], data['description']) == (text, text)
