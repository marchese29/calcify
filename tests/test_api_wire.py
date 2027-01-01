"""The model as wire shapes, the event each change gives, and the bytes of an event."""

import json
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from datetime import time as clock_time
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from calcify.api import schemas
from calcify.api.wire import (
    Event,
    ListRemovedEvent,
    ListUpsertedEvent,
    MemberRemovedEvent,
    MemberUpsertedEvent,
    TaskRemovedEvent,
    TaskUpsertedEvent,
    TemplateRemovedEvent,
    TemplateUpsertedEvent,
    change_event,
    encode,
    snapshot_event,
    template_change_event,
    wire_finished_task,
    wire_list,
    wire_member,
    wire_task,
    wire_template,
)
from calcify.model.changes import (
    ListAdded,
    ListChange,
    ListRemoved,
    ListUpdated,
    SyncCause,
    SyncFinished,
    TaskAdded,
    TaskChange,
    TaskDeleted,
    TaskUpdated,
    TemplateAdded,
    TemplateChange,
    TemplateDeleted,
    TemplateStarted,
    TemplateUpdated,
)
from calcify.model.duration import CalendarDuration, Months
from calcify.model.tasks import Alarm, Member, Task, TaskList, TaskRemovedReason, TaskState, TaskStatus
from calcify.model.templates import (
    Action,
    AfterCompletionSchedule,
    AssigneeRule,
    CalendarSchedule,
    CreateAction,
    FixedAssignee,
    InstanceChanges,
    NoAssignee,
    NoDeadline,
    NoSchedule,
    OffsetDue,
    RotationAssignee,
    Schedule,
    ScheduleDue,
    Template,
    UpdateAction,
)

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
    one_time=True,
)


def _data(event: Event) -> dict[str, Any]:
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
        'state': None,
        'blocked_reason': None,
        'one_time': True,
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
        'state': None,
        'blocked_reason': None,
        'one_time': False,
    }


@pytest.mark.parametrize(
    ('status', 'shown'),
    [
        (TaskStatus.NEEDS_ACTION, ('blocked', 'No bags')),
        (TaskStatus.COMPLETED, (None, None)),
        (TaskStatus.CANCELLED, (None, None)),
    ],
)
def test_only_an_open_task_is_sent_with_its_state_and_reason(status: TaskStatus, shown: tuple[str | None, str | None]):
    task = replace(BARE, status=status, state=TaskState.BLOCKED, blocked_reason='No bags', one_time=True)

    data = _data(TaskUpsertedEvent(wire_task(task)))

    assert (data['state'], data['blocked_reason'], data['one_time']) == (*shown, True)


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


def test_a_finished_task_is_the_task_as_sent_with_the_time_it_finished():
    task = replace(FULL, state=TaskState.BLOCKED, blocked_reason='No bags')

    finished = wire_finished_task(task)

    assert finished.model_dump(mode='json') == {
        **wire_task(task).model_dump(mode='json'),
        'finished_at': '2027-01-06T08:30:00-05:00',
    }
    assert (finished.state, finished.blocked_reason) == (None, None)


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


def _template(*actions: Action, schedule: Schedule | None = None, assignee: AssigneeRule | None = None) -> Template:
    return Template(
        id='bins',
        summary='Take out the bins',
        description=None,
        priority=0,
        categories=('outside',),
        alarm=Alarm(CalendarDuration(seconds=3600)),
        list_id='home',
        schedule=NoSchedule() if schedule is None else schedule,
        due_rule=NoDeadline(),
        assignee=NoAssignee() if assignee is None else assignee,
        on_completed=actions,
        apply_edits_to_open_instances=False,
    )


def test_a_snapshot_holds_the_members_lists_templates_and_tasks():
    members, lists = [Member('dan', 'Dan')], [TaskList('home', 'Home')]
    event = snapshot_event(members, lists, [_template()], [BARE], ZoneInfo('Europe/Paris'))

    assert encode(event).startswith(b'event: snapshot\n')
    assert _data(event) == {
        'members': [{'id': 'dan', 'name': 'Dan'}],
        'lists': [{'id': 'home', 'name': 'Home'}],
        'templates': [_data(TemplateUpsertedEvent(wire_template(_template())))],
        'tasks': [_data(TaskUpsertedEvent(wire_task(BARE)))],
        'timezone': 'Europe/Paris',
    }


def test_an_empty_snapshot_has_every_key():
    assert _data(snapshot_event([], [], [], [], ZoneInfo('Europe/Paris'))) == {
        'members': [],
        'lists': [],
        'templates': [],
        'tasks': [],
        'timezone': 'Europe/Paris',
    }


@pytest.mark.parametrize(
    ('change', 'event'),
    [
        (TemplateAdded(_template()), TemplateUpsertedEvent(wire_template(_template()))),
        (
            TemplateUpdated(
                _template(),
                _template(schedule=AfterCompletionSchedule(CalendarDuration(days=4))),
                datetime(2027, 1, 6, tzinfo=UTC_MINUS_5),
            ),
            TemplateUpsertedEvent(wire_template(_template(schedule=AfterCompletionSchedule(CalendarDuration(days=4))))),
        ),
        (TemplateDeleted(_template()), TemplateRemovedEvent(wire_template(_template()))),
        (TemplateStarted(_template()), TemplateUpsertedEvent(wire_template(_template()))),
    ],
    ids=['added', 'updated', 'deleted', 'started'],
)
def test_each_template_change_gives_its_event(change: TemplateChange, event: Event):
    assert template_change_event(change) == event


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


def test_the_end_of_a_sync_pass_gives_no_event():
    finished = SyncFinished(datetime(2027, 1, 6, tzinfo=UTC_MINUS_5), complete=True, cause=SyncCause.POLL)

    assert change_event(finished) is None


@pytest.mark.parametrize(
    ('event', 'name'),
    [(TemplateUpsertedEvent, 'template.upserted'), (TemplateRemovedEvent, 'template.removed')],
)
def test_a_template_event_holds_the_whole_template(
    event: type[TemplateUpsertedEvent | TemplateRemovedEvent], name: str
):
    template = _template(
        CreateAction('bins', ScheduleDue(), None),
        CreateAction('wash', OffsetDue(CalendarDuration(seconds=4 * 3600)), 'yard'),
        schedule=CalendarSchedule('FREQ=WEEKLY;BYDAY=TU', date(2027, 1, 5), clock_time(19, 30)),
    )

    made = event(wire_template(template))

    assert encode(made).startswith(f'event: {name}\n'.encode())
    assert _data(made) == {
        'id': 'bins',
        'summary': 'Take out the bins',
        'description': None,
        'priority': 0,
        'categories': ['outside'],
        'alarm': {'before_due': 'PT1H'},
        'list_id': 'home',
        'schedule': {
            'kind': 'calendar',
            'pattern': 'FREQ=WEEKLY;BYDAY=TU',
            'starts': '2027-01-05',
            'time': '19:30:00',
            'weekend': 'keep',
        },
        'due_rule': {'kind': 'no_deadline'},
        'assignee': {'kind': 'nobody'},
        'on_completed': [
            {'kind': 'create', 'template_id': 'bins', 'due': {'kind': 'schedule'}, 'list_id': None},
            {'kind': 'create', 'template_id': 'wash', 'due': {'kind': 'offset', 'offset': 'PT4H'}, 'list_id': 'yard'},
        ],
        'settings': {'apply_edits_to_open_instances': False},
    }


@pytest.mark.parametrize(
    ('schedule', 'shown'),
    [
        (NoSchedule(), {'kind': 'none'}),
        (
            AfterCompletionSchedule(CalendarDuration(days=4)),
            {'kind': 'after_completion', 'interval': 'P4D', 'time': None},
        ),
        (AfterCompletionSchedule(Months(3)), {'kind': 'after_completion', 'interval': 'P3M', 'time': None}),
    ],
    ids=['none', 'after completion', 'in months'],
)
def test_a_schedule_goes_on_the_wire_with_its_kind(schedule: Schedule, shown: dict[str, object]):
    assert _data(TemplateUpsertedEvent(wire_template(_template(schedule=schedule))))['schedule'] == shown


@pytest.mark.parametrize(
    ('rule', 'shown'),
    [
        (NoAssignee(), {'kind': 'nobody'}),
        (FixedAssignee('dan'), {'kind': 'fixed', 'member': 'dan'}),
        (RotationAssignee(('sam', 'dan')), {'kind': 'rotation', 'members': ['sam', 'dan']}),
    ],
    ids=['nobody', 'fixed', 'rotation'],
)
def test_an_assignee_rule_goes_on_the_wire_with_its_kind(rule: AssigneeRule, shown: dict[str, object]):
    assert _data(TemplateUpsertedEvent(wire_template(_template(assignee=rule))))['assignee'] == shown


@pytest.mark.parametrize(
    ('changes', 'shown'),
    [
        (InstanceChanges(), {}),
        (InstanceChanges(assignee='sam'), {'assignee': 'sam'}),
        (InstanceChanges(assignee=None, description=None), {'assignee': None, 'description': None}),
        (
            InstanceChanges(summary='Bins', priority=0, categories=(), alarm=Alarm(CalendarDuration())),
            {'summary': 'Bins', 'priority': 0, 'categories': [], 'alarm': {'before_due': 'PT0S'}},
        ),
    ],
    ids=['nothing', 'the assignee', 'cleared', 'the rest'],
)
def test_a_kept_field_is_left_out_wherever_a_template_is_encoded(changes: InstanceChanges, shown: dict[str, object]):
    stored = _template(UpdateAction('wash', changes))
    template = wire_template(stored)
    app = FastAPI()

    @app.get('/template')
    def get_template() -> schemas.Template:
        return template

    encoded = [
        _data(TemplateUpsertedEvent(template)),
        _data(snapshot_event([], [], [stored], [], ZoneInfo('Europe/Paris')))['templates'][0],
        TestClient(app).get('/template').json(),
    ]

    for data in encoded:
        (action,) = data['on_completed']
        assert action == {'kind': 'update', 'template_id': 'wash', 'changes': shown}
        read_back = schemas.InstanceChanges.model_validate(action['changes'])
        assert read_back.model_fields_set == set(shown)


def test_line_breaks_in_text_stay_inside_the_one_data_line():
    text = 'one\ntwo\r\nthree\u2028four \N{WASTEBASKET} data: x'

    encoded = encode(_upserted(replace(BARE, summary=text, description=text)))

    event_line, data_line, *rest = encoded.split(b'\n')
    assert event_line == b'event: task.upserted'
    assert rest == [b'', b'']
    assert b'\r' not in encoded
    data = json.loads(data_line.removeprefix(b'data: '))
    assert (data['summary'], data['description']) == (text, text)
