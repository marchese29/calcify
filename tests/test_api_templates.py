"""The template routes, served by uvicorn so that an event stream can stay open beside them."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import date
from typing import Any
from uuid import UUID

import httpx2
import pytest
from fastapi.testclient import TestClient

from calcify.api import Context, attach
from calcify.api.schemas import TemplatePatch
from calcify.api.wire import wire_template
from calcify.app import app
from calcify.db import Identity
from calcify.model.tasks import Task
from calcify.model.templates import CreateAction, FixedAssignee, ScheduleDue, Template
from calcify.state import State, load_state
from tests.state.helpers import CHORES, ERRANDS
from tests.support.api import a_template, every_field_task, session_cookie, sign_in
from tests.support.event_stream import Event, EventStream, serving
from tests.support.reactor import reacting
from tests.support.task_store import InMemoryTaskStore

EMPTY = a_template('empty-dishwasher', 'Empty dishwasher')
"""A template that is already stored, for actions to name."""

MINIMAL: dict[str, Any] = {'summary': 'Start dishwasher', 'list_id': CHORES.id}

DEFAULTS: dict[str, Any] = {
    'description': None,
    'priority': 0,
    'categories': [],
    'alarm': None,
    'schedule': {'kind': 'none'},
    'due_rule': {'kind': 'same_day'},
    'assignee': {'kind': 'nobody'},
    'on_completed': [],
}

EVERY_FIELD: dict[str, Any] = {
    'summary': 'Start dishwasher',
    'description': 'Use a tablet',
    'priority': 3,
    'categories': ['kitchen', 'evening'],
    'alarm': {'before_due': 'PT15M'},
    'list_id': CHORES.id,
    'schedule': {
        'kind': 'calendar',
        'pattern': 'FREQ=DAILY',
        'starts': '2027-01-02',
        'time': '19:30:00',
        'weekend': 'after',
    },
    'due_rule': {'kind': 'window', 'length': 'P7D'},
    'assignee': {'kind': 'rotation', 'members': ['sam', 'dan']},
    'on_completed': [
        {
            'kind': 'create',
            'template_id': EMPTY.id,
            'due': {'kind': 'offset', 'offset': 'PT4H'},
            'list_id': ERRANDS.id,
        },
        {'kind': 'create', 'template_id': EMPTY.id, 'due': {'kind': 'schedule'}, 'list_id': None},
        {
            'kind': 'update',
            'template_id': EMPTY.id,
            'changes': {
                'summary': 'Empty it now',
                'description': 'Before bed',
                'priority': 1,
                'categories': ['urgent'],
                'alarm': {'before_due': 'PT1H'},
                'assignee': 'sam',
            },
        },
    ],
}


def patch_body(body: dict[str, Any]) -> dict[str, Any]:
    """``body`` as a PATCH that reaches no instance, unless it says otherwise."""
    return {'change_open_instances': False} | body


def body_of(method: str, body: dict[str, Any]) -> dict[str, Any]:
    """``body`` as ``method`` takes it."""
    return patch_body(body) if method == 'PATCH' else body


@dataclass
class Calcify:
    """The served app with a stream open on it, past its snapshot."""

    context: Context
    client: httpx2.AsyncClient
    stream: EventStream

    def stored(self, template_id: str) -> Any:
        """The stored template as a client reads it."""
        template = self.context.database.template(template_id)
        assert template is not None
        return wire_template(template).model_dump(mode='json')

    async def create(self, body: dict[str, Any]) -> Any:
        """Creates a template, and checks that the database and the stream have what was answered."""
        response = await self.client.post('/api/templates', json=body)
        assert response.status_code == 201
        created = response.json()
        assert self.stored(created['id']) == created
        assert await self.stream.event() == Event('template.upserted', created)
        return created

    async def change(self, template_id: str, body: dict[str, Any]) -> Any:
        """Patches a template, and checks that the database and the stream have what was answered."""
        response = await self.client.patch(f'/api/templates/{template_id}', json=patch_body(body))
        assert response.status_code == 200
        changed = response.json()
        assert self.stored(template_id) == changed
        assert await self.stream.event() == Event('template.upserted', changed)
        return changed

    async def assert_nothing_happened(self, stored: tuple[Template, ...] = (EMPTY,)):
        """The database holds just ``stored``, and the next event is that of a change made now."""
        assert self.context.database.templates() == stored
        marker = a_template('marker')
        await self.context.templates.add(marker)
        assert (await self.stream.event()).data['id'] == marker.id


type Test = Callable[[Calcify], Awaitable[None]]


@pytest.fixture
def run(attached: Context) -> Callable[[Test], None]:
    """Runs a test on one event loop. The members are ``dan``, who is signed in, ``sam`` and the removed ``gone``."""

    def run(test: Test):
        async def main():
            state = await load_state(InMemoryTaskStore([CHORES, ERRANDS]))
            context = replace(attached, feed=state, writer=state)
            attach(app, context)
            token = sign_in(context)
            _ = sign_in(context, Identity('sub-2', 'Sam'))
            _ = context.database.remove_member(context.database.sign_in(Identity('sub-3', 'Gone')).member.id)
            context.database.add_template(EMPTY)
            async with (
                serving(app) as url,
                httpx2.AsyncClient(base_url=url, headers=session_cookie(token), trust_env=False) as client,
                client.stream('GET', '/api/events') as response,
            ):
                stream = EventStream(response)
                assert (await stream.event()).name == 'snapshot'
                await test(Calcify(context, client, stream))

        asyncio.run(main())

    return run


def test_every_field_of_a_body_is_kept(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        created = await calcify.create(EVERY_FIELD)

        assert str(UUID(created['id'])) == created['id']
        assert created == EVERY_FIELD | {'id': created['id']}

    run(test)


@pytest.mark.parametrize(
    'schedule',
    [
        {'kind': 'after_completion', 'interval': 'P4D', 'time': '08:00:00'},
        {'kind': 'after_completion', 'interval': 'PT4H', 'time': None},
        {'kind': 'after_completion', 'interval': 'P3M', 'time': '08:00:00'},
        {
            'kind': 'calendar',
            'pattern': 'FREQ=WEEKLY;BYDAY=TU',
            'starts': '2027-01-05',
            'time': None,
            'weekend': 'keep',
        },
        {'kind': 'none'},
    ],
)
def test_each_schedule_is_kept(run: Callable[[Test], None], schedule: dict[str, Any]):
    async def test(calcify: Calcify):
        assert (await calcify.create(MINIMAL | {'schedule': schedule}))['schedule'] == schedule

    run(test)


@pytest.mark.parametrize(
    ('named', 'shown'),
    [
        pytest.param({}, 'keep', id='left out'),
        *(pytest.param({'weekend': value}, value, id=value) for value in ('keep', 'before', 'after')),
    ],
)
def test_each_weekend_rule_is_taken_and_shown(run: Callable[[Test], None], named: dict[str, str], shown: str):
    schedule = calendar('FREQ=DAILY') | named

    async def test(calcify: Calcify):
        created = await calcify.create(MINIMAL | {'schedule': schedule})
        other = await calcify.create(MINIMAL)

        changed = await calcify.change(other['id'], {'schedule': schedule})

        assert (created['schedule']['weekend'], changed['schedule']['weekend']) == (shown, shown)
        async with calcify.client.stream('GET', '/api/events') as later:
            snapshot = await EventStream(later).event()
            held = {template['id']: template['schedule'] for template in snapshot.data['templates']}
            assert (held[created['id']]['weekend'], held[other['id']]['weekend']) == (shown, shown)

    run(test)


@pytest.mark.parametrize(
    'schedule',
    [
        pytest.param({'kind': 'calendar', 'pattern': 'FREQ=DAILY', 'starts': '2027-01-05', 'weekend': None}, id='null'),
        pytest.param(
            {'kind': 'calendar', 'pattern': 'FREQ=DAILY', 'starts': '2027-01-05', 'weekend': 'skip'}, id='unknown'
        ),
        pytest.param({'kind': 'after_completion', 'interval': 'P4D', 'weekend': 'keep'}, id='after completion'),
        pytest.param({'kind': 'none', 'weekend': 'keep'}, id='no schedule'),
    ],
)
@pytest.mark.parametrize(('method', 'path'), [('POST', '/api/templates'), ('PATCH', f'/api/templates/{EMPTY.id}')])
def test_a_refused_weekend_rule_changes_nothing(
    run: Callable[[Test], None], method: str, path: str, schedule: dict[str, Any]
):
    async def test(calcify: Calcify):
        response = await calcify.client.request(method, path, json=body_of(method, MINIMAL | {'schedule': schedule}))

        assert response.status_code == 422
        await calcify.assert_nothing_happened()

    run(test)


@pytest.mark.parametrize('named', [{'starts': None}, {}], ids=['null', 'left out'])
def test_a_calendar_schedule_needs_no_first_date(run: Callable[[Test], None], named: dict[str, None]):
    schedule = {'kind': 'calendar', 'pattern': 'FREQ=DAILY;INTERVAL=7;BYDAY=MO'} | named

    async def test(calcify: Calcify):
        created = await calcify.create(MINIMAL | {'schedule': schedule})

        assert created['schedule']['starts'] is None
        async with calcify.client.stream('GET', '/api/events') as later:
            snapshot = await EventStream(later).event()
            held = {template['id']: template['schedule'] for template in snapshot.data['templates']}
            assert held[created['id']]['starts'] is None

    run(test)


@pytest.mark.parametrize('named', [{'starts': None}, {}], ids=['null', 'left out'])
def test_a_patch_keeps_the_first_date_unless_it_names_the_schedule(run: Callable[[Test], None], named: dict[str, None]):
    async def test(calcify: Calcify):
        template_id = (await calcify.create(MINIMAL | {'schedule': calendar('FREQ=DAILY')}))['id']

        renamed = await calcify.change(template_id, {'summary': 'Renamed'})
        cleared = await calcify.change(template_id, {'schedule': {'kind': 'calendar', 'pattern': 'FREQ=DAILY'} | named})

        assert (renamed['schedule']['starts'], cleared['schedule']['starts']) == ('2027-01-05', None)

    run(test)


def test_an_interval_in_months_is_patched_in_and_shown_in_the_snapshot(run: Callable[[Test], None]):
    schedule = after_completion('P3M')

    async def test(calcify: Calcify):
        template_id = (await calcify.create(MINIMAL))['id']

        assert (await calcify.change(template_id, {'schedule': schedule}))['schedule'] == schedule
        async with calcify.client.stream('GET', '/api/events') as later:
            snapshot = await EventStream(later).event()
            held = {template['id']: template['schedule'] for template in snapshot.data['templates']}
            assert held[template_id] == schedule

    run(test)


@pytest.mark.parametrize(
    'body',
    [
        *(
            pytest.param({'schedule': {'kind': 'after_completion', 'interval': interval}}, id=name)
            for name, interval in [
                ('zero months', 'P0M'),
                ('too many months', 'P1201M'),
                ('signed months', '-P1M'),
                ('months and days', 'P1M2D'),
                ('years', 'P1Y'),
                ('no count', 'PM'),
                ('5000 digits', f'P{"9" * 5000}M'),
            ]
        ),
        pytest.param({'alarm': {'before_due': 'P1M'}}, id='alarm in months'),
        pytest.param(
            {'on_completed': [{'kind': 'create', 'due': {'kind': 'offset', 'offset': 'P1M'}}]}, id='offset in months'
        ),
    ],
)
def test_a_refused_duration_changes_nothing(run: Callable[[Test], None], body: dict[str, Any]):
    async def test(calcify: Calcify):
        created = await calcify.client.post('/api/templates', json=MINIMAL | body)
        patched = await calcify.client.patch(f'/api/templates/{EMPTY.id}', json=patch_body(body))

        assert (created.status_code, patched.status_code) == (422, 422)
        await calcify.assert_nothing_happened()

    run(test)


def test_a_body_with_only_a_summary_and_a_list_gets_the_defaults(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        created = await calcify.create(MINIMAL)

        assert created == MINIMAL | DEFAULTS | {'id': created['id']}

    run(test)


@pytest.mark.parametrize('named', [{}, {'template_id': None}], ids=['left out', 'null'])
def test_an_action_that_names_no_template_means_the_new_one(run: Callable[[Test], None], named: dict[str, None]):
    actions: list[dict[str, Any]] = [{'kind': 'create'} | named, {'kind': 'update', 'changes': {}} | named]

    async def test(calcify: Calcify):
        created = await calcify.create(MINIMAL | {'on_completed': actions})

        assert [action['template_id'] for action in created['on_completed']] == [created['id']] * 2

    run(test)


@pytest.mark.parametrize(
    ('changes', 'kept'),
    [
        ({'assignee': 'sam'}, {'assignee': 'sam'}),
        (dict.fromkeys(('description', 'alarm', 'assignee')), dict.fromkeys(('description', 'alarm', 'assignee'))),
        ({'priority': None, 'categories': None}, {'priority': 0, 'categories': []}),
    ],
    ids=['only the assignee', 'cleared', 'cleared to empty'],
)
def test_an_update_keeps_only_what_it_names(run: Callable[[Test], None], changes: dict[str, Any], kept: dict[str, Any]):
    body = MINIMAL | {'on_completed': [{'kind': 'update', 'changes': changes}]}

    async def test(calcify: Calcify):
        [action] = (await calcify.create(body))['on_completed']

        assert action['changes'] == kept

    run(test)


@pytest.mark.parametrize(
    ('rule', 'shown'),
    [
        pytest.param({'kind': 'same_day'}, {'kind': 'same_day'}, id='same day'),
        pytest.param({'kind': 'window', 'length': 'P7D'}, {'kind': 'window', 'length': 'P7D'}, id='a week'),
        pytest.param({'kind': 'window', 'length': 'P2W'}, {'kind': 'window', 'length': 'P14D'}, id='two weeks'),
        pytest.param({'kind': 'window', 'length': 'P36525D'}, {'kind': 'window', 'length': 'P36525D'}, id='longest'),
        pytest.param({'kind': 'no_deadline'}, {'kind': 'no_deadline'}, id='no deadline'),
    ],
)
def test_each_due_rule_is_kept_and_replaced(run: Callable[[Test], None], rule: dict[str, Any], shown: dict[str, Any]):
    async def test(calcify: Calcify):
        created = await calcify.create(MINIMAL | {'due_rule': rule})
        other = await calcify.create(MINIMAL | {'due_rule': {'kind': 'window', 'length': 'P1D'}})

        changed = await calcify.change(other['id'], {'due_rule': rule})
        renamed = await calcify.change(other['id'], {'summary': 'Renamed'})

        assert (created['due_rule'], changed['due_rule'], renamed['due_rule']) == (shown, shown, shown)
        async with calcify.client.stream('GET', '/api/events') as later:
            snapshot = await EventStream(later).event()
            held = {template['id']: template['due_rule'] for template in snapshot.data['templates']}
            assert (held[created['id']], held[other['id']]) == (shown, shown)

    run(test)


@pytest.mark.parametrize(
    'rule',
    [
        pytest.param(None, id='null'),
        pytest.param({'kind': 'window'}, id='no length'),
        *(
            pytest.param({'kind': 'window', 'length': length}, id=length)
            for length in ('P0D', '-P1D', 'PT24H', 'P1M', 'P36526D')
        ),
    ],
)
@pytest.mark.parametrize(('method', 'path'), [('POST', '/api/templates'), ('PATCH', f'/api/templates/{EMPTY.id}')])
def test_a_refused_due_rule_changes_nothing(run: Callable[[Test], None], method: str, path: str, rule: object):
    async def test(calcify: Calcify):
        response = await calcify.client.request(method, path, json=body_of(method, MINIMAL | {'due_rule': rule}))

        assert response.status_code == 422
        await calcify.assert_nothing_happened()

    run(test)


RULES = [
    pytest.param({'kind': 'fixed', 'member': 'dan'}, id='fixed'),
    pytest.param({'kind': 'rotation', 'members': ['sam', 'dan']}, id='rotation'),
    pytest.param({'kind': 'nobody'}, id='nobody'),
]


@pytest.mark.parametrize('rule', RULES)
def test_each_assignee_rule_is_kept_and_replaced(run: Callable[[Test], None], rule: dict[str, Any]):
    async def test(calcify: Calcify):
        created = await calcify.create(MINIMAL | {'assignee': rule})
        other = await calcify.create(MINIMAL | {'assignee': {'kind': 'fixed', 'member': 'sam'}})

        changed = await calcify.change(other['id'], {'assignee': rule})

        assert (created['assignee'], changed['assignee']) == (rule, rule)
        async with calcify.client.stream('GET', '/api/events') as later:
            snapshot = await EventStream(later).event()
            held = {template['id']: template['assignee'] for template in snapshot.data['templates']}
            assert (held[created['id']], held[other['id']]) == (rule, rule)

    run(test)


REFUSED_BODIES = [
    pytest.param({'assignee': None}, id='null rule'),
    pytest.param({'assignee': {'kind': 'rotation', 'members': []}}, id='empty rotation'),
    pytest.param({'assignee': {'kind': 'rotation', 'members': ['dan', 'dan']}}, id='a member twice'),
    *(
        pytest.param({'on_completed': [{'kind': 'create', 'assignee': value}]}, id=f'action with {value!r}')
        for value in (None, 'dan', {'kind': 'nobody'})
    ),
]


@pytest.mark.parametrize(('method', 'path'), [('POST', '/api/templates'), ('PATCH', f'/api/templates/{EMPTY.id}')])
@pytest.mark.parametrize('body', REFUSED_BODIES)
def test_a_refused_assignee_changes_nothing(run: Callable[[Test], None], method: str, path: str, body: dict[str, Any]):
    async def test(calcify: Calcify):
        response = await calcify.client.request(method, path, json=body_of(method, MINIMAL | body))

        assert response.status_code == 422
        await calcify.assert_nothing_happened()

    run(test)


UNKNOWN_IDS = [
    pytest.param({'list_id': 'nowhere'}, 'nowhere', id='list'),
    pytest.param({'on_completed': [{'kind': 'create', 'list_id': 'nowhere'}]}, 'nowhere', id='action list'),
    pytest.param({'on_completed': [{'kind': 'create', 'template_id': 'nothing'}]}, 'nothing', id='template'),
    pytest.param({'assignee': {'kind': 'fixed', 'member': 'nobody'}}, 'nobody', id='fixed member'),
    pytest.param({'assignee': {'kind': 'rotation', 'members': ['dan', 'nobody']}}, 'nobody', id='rotation member'),
    pytest.param(
        {'on_completed': [{'kind': 'update', 'changes': {'assignee': 'nobody'}}]}, 'nobody', id='update assignee'
    ),
    pytest.param({'assignee': {'kind': 'fixed', 'member': 'gone'}}, 'gone', id='removed member'),
    pytest.param({'assignee': {'kind': 'rotation', 'members': ['gone', 'dan']}}, 'gone', id='removed, first in turn'),
    pytest.param({'assignee': {'kind': 'rotation', 'members': ['dan', 'gone']}}, 'gone', id='removed, later in turn'),
]


@pytest.mark.parametrize(('body', 'unknown'), UNKNOWN_IDS)
def test_an_unknown_id_is_refused(run: Callable[[Test], None], body: dict[str, Any], unknown: str):
    async def test(calcify: Calcify):
        response = await calcify.client.post('/api/templates', json=MINIMAL | body)

        assert response.status_code == 422
        assert repr(unknown) in response.json()['detail']
        await calcify.assert_nothing_happened()

    run(test)


def calendar(pattern: str, starts: str | None = '2027-01-05') -> dict[str, Any]:
    return {'kind': 'calendar', 'pattern': pattern, 'starts': starts}


def after_completion(interval: str, time: str | None = None) -> dict[str, Any]:
    return {'kind': 'after_completion', 'interval': interval, 'time': time}


NO_REPEAT = 'the pattern does not repeat: '
BAD_START = 'the start is not in the years 1900 to 2199: '
BAD_INTERVAL = 'the interval must be more than zero and at most 36525 days'

REFUSED_SCHEDULES = [
    pytest.param(calendar('FREQ=WEEKLY;BYDAY=TU;COUNT=3'), 'an unknown or repeated part: COUNT', id='count'),
    pytest.param(calendar('FREQ=HOURLY'), 'FREQ must be DAILY, WEEKLY, MONTHLY or YEARLY', id='hourly'),
    pytest.param(calendar('FREQ=DAILY;INTERVAL=0'), 'INTERVAL must be at least 1', id='zero step'),
    pytest.param(calendar('FREQ=MONTHLY;BYDAY=1MO,8MO'), 'a number out of range in BYDAY: 8MO', id='eighth Monday'),
    pytest.param(
        calendar('FREQ=DAILY;BYMONTH=2;BYMONTHDAY=-30'),
        NO_REPEAT + "'FREQ=DAILY;BYMONTH=2;BYMONTHDAY=-30'",
        id='no points',
    ),
    pytest.param(calendar('FREQ=YEARLY;INTERVAL=500'), NO_REPEAT + "'FREQ=YEARLY;INTERVAL=500'", id='one point'),
    pytest.param(calendar('DAILY', None), "not NAME=VALUE: 'DAILY'", id='malformed, no first date'),
    pytest.param(
        calendar('FREQ=DAILY;INTERVAL=99999999', None),
        NO_REPEAT + "'FREQ=DAILY;INTERVAL=99999999'",
        id='one point, no first date',
    ),
    pytest.param(
        calendar('FREQ=DAILY;BYMONTH=2;BYMONTHDAY=-30', None),
        NO_REPEAT + "'FREQ=DAILY;BYMONTH=2;BYMONTHDAY=-30'",
        id='no points, no first date',
    ),
    pytest.param(calendar('FREQ=DAILY', '1899-12-31'), BAD_START + '1899-12-31', id='start too early'),
    pytest.param(calendar('FREQ=DAILY', '2200-01-01'), BAD_START + '2200-01-01', id='start too late'),
    pytest.param(after_completion('PT0S'), BAD_INTERVAL, id='zero interval'),
    pytest.param(after_completion('-P1D'), BAD_INTERVAL, id='negative interval'),
    pytest.param(after_completion('P36526D'), BAD_INTERVAL, id='interval too long'),
    pytest.param(
        after_completion('PT4H', '08:00:00'),
        'an interval that is not whole days takes no time of day',
        id='hours with a time',
    ),
]


@pytest.mark.parametrize(('schedule', 'detail'), REFUSED_SCHEDULES)
def test_a_refused_schedule_stores_no_template(run: Callable[[Test], None], schedule: dict[str, Any], detail: str):
    async def test(calcify: Calcify):
        response = await calcify.client.post('/api/templates', json=MINIMAL | {'schedule': schedule})

        assert (response.status_code, response.json()) == (422, {'detail': detail})
        await calcify.assert_nothing_happened()

    run(test)


def test_a_blank_title_is_refused(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        response = await calcify.client.post('/api/templates', json=MINIMAL | {'summary': '  '})

        assert response.status_code == 422
        await calcify.assert_nothing_happened()

    run(test)


CHANGES: dict[str, Any] = {
    'summary': 'Run the dishwasher',
    'description': 'Eco cycle',
    'priority': 5,
    'categories': ['chores'],
    'alarm': {'before_due': 'PT30M'},
    'list_id': ERRANDS.id,
    'schedule': {'kind': 'after_completion', 'interval': 'P4D', 'time': '08:00:00'},
    'due_rule': {'kind': 'no_deadline'},
    'assignee': {'kind': 'fixed', 'member': 'dan'},
    'on_completed': [{'kind': 'create', 'template_id': EMPTY.id, 'due': {'kind': 'schedule'}, 'list_id': None}],
}
"""A value for each template field of ``TemplatePatch`` that differs from the one in ``EVERY_FIELD``."""


def test_there_is_a_change_for_every_field_of_a_patch():
    assert CHANGES.keys() == TemplatePatch.model_fields.keys() - {'change_open_instances'}


@pytest.mark.parametrize('field', CHANGES)
def test_a_patch_changes_only_the_field_it_names(run: Callable[[Test], None], field: str):
    async def test(calcify: Calcify):
        created = await calcify.create(EVERY_FIELD)

        changed = await calcify.change(created['id'], {field: CHANGES[field]})

        assert changed == created | {field: CHANGES[field]}

    run(test)


def test_null_clears_a_field(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        created = await calcify.create(EVERY_FIELD)
        cleared: dict[str, Any] = dict.fromkeys(('description', 'alarm', 'priority', 'categories'))

        changed = await calcify.change(created['id'], cleared)

        assert changed == created | {'description': None, 'alarm': None, 'priority': 0, 'categories': []}

    run(test)


@pytest.mark.parametrize('change_open_instances', [True, False])
def test_a_patch_that_names_no_field_of_the_template_changes_nothing(
    run: Callable[[Test], None], change_open_instances: bool
):
    async def test(calcify: Calcify):
        created = await calcify.create(EVERY_FIELD)

        changed = await calcify.change(created['id'], {'change_open_instances': change_open_instances})

        assert changed == created

    run(test)


@pytest.mark.parametrize(
    'body',
    [
        pytest.param({}, id='empty'),
        pytest.param({'summary': 'Renamed'}, id='left out'),
        pytest.param({'summary': 'Renamed', 'change_open_instances': None}, id='null'),
    ],
)
def test_a_patch_that_does_not_say_what_it_reaches_is_refused(run: Callable[[Test], None], body: dict[str, Any]):
    async def test(calcify: Calcify):
        response = await calcify.client.patch(f'/api/templates/{EMPTY.id}', json=body)

        assert response.status_code == 422
        assert [error['loc'] for error in response.json()['detail']] == [['body', 'change_open_instances']]
        await calcify.assert_nothing_happened()

    run(test)


def held_state(calcify: Calcify) -> State:
    state = calcify.context.writer
    assert isinstance(state, State)
    return state


def test_an_edit_for_open_instances_writes_each_of_them_once(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        template_id = (await calcify.create(MINIMAL))['id']
        state = held_state(calcify)
        for uid in ('one', 'two'):
            held = Task(CHORES.id, uid, '', MINIMAL['summary'], due=date(2027, 1, 10), template_id=template_id)
            _ = await state.create(held)
            assert (await calcify.stream.event()).name == 'task.upserted'
        body: dict[str, Any] = {
            'summary': 'Renamed',
            'due_rule': {'kind': 'window', 'length': 'P7D'},
            'assignee': {'kind': 'fixed', 'member': 'dan'},
            'change_open_instances': True,
        }

        async with reacting(calcify.context, state) as settled:
            response = await calcify.client.patch(f'/api/templates/{template_id}', json=body)
            assert response.status_code == 200
            events = [await calcify.stream.event() for _ in range(3)]
            await settled()

        assert [event.data for event in events if event.name == 'template.upserted'] == [response.json()]
        written = [event.data for event in events if event.name == 'task.upserted']
        assert sorted((task['uid'], task['summary'], task['due'], task['assignee']) for task in written) == [
            ('one', 'Renamed', '2027-01-17', 'dan'),
            ('two', 'Renamed', '2027-01-17', 'dan'),
        ]
        await calcify.assert_nothing_happened(calcify.context.database.templates())

    run(test)


def test_an_edit_not_for_open_instances_reaches_only_those_made_afterwards(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        template_id = (await calcify.create(MINIMAL))['id']
        state = held_state(calcify)
        held = await state.create(Task(CHORES.id, 'held', '', 'Held', due=date(2027, 1, 10), template_id=template_id))
        assert (await calcify.stream.event()).name == 'task.upserted'
        body: dict[str, Any] = {
            'summary': 'Renamed',
            'description': 'Eco cycle',
            'priority': 5,
            'categories': ['chores'],
            'alarm': {'before_due': 'PT30M'},
            'list_id': ERRANDS.id,
            'schedule': {'kind': 'calendar', 'pattern': 'FREQ=MONTHLY;BYMONTHDAY=20', 'starts': '2035-01-01'},
            'due_rule': {'kind': 'window', 'length': 'P7D'},
            'assignee': {'kind': 'fixed', 'member': 'dan'},
            'on_completed': [{'kind': 'create'}],
        }

        async with reacting(calcify.context, state) as settled:
            _ = await calcify.change(template_id, body)
            await settled()
        response = await calcify.client.post(f'/api/templates/{template_id}/instances', json={})
        assert response.status_code == 201

        # the next event, so the one that was open had none
        made = await calcify.stream.event()
        assert (made.name, made.data['uid']) == ('task.upserted', response.json()['uid'])
        fields = ('summary', 'description', 'priority', 'categories', 'alarm', 'list_id', 'assignee', 'due')
        assert {name: made.data[name] for name in fields} == {
            **{name: body[name] for name in fields[:-2]},
            'assignee': 'dan',
            'due': '2035-01-27',
        }
        assert next(task for task in state.tasks() if task.uid == 'held') == held

    run(test)


@pytest.mark.parametrize('sent', ['left out', 'null', 'its own id'])
def test_a_patched_action_that_names_no_other_template_means_this_one(run: Callable[[Test], None], sent: str):
    async def test(calcify: Calcify):
        template_id = (await calcify.create(MINIMAL))['id']
        ways: dict[str, dict[str, Any]] = {
            'left out': {},
            'null': {'template_id': None},
            'its own id': {'template_id': template_id},
        }
        actions: list[dict[str, Any]] = [
            {'kind': 'create'} | ways[sent],
            {'kind': 'update', 'changes': {}} | ways[sent],
        ]

        changed = await calcify.change(template_id, {'on_completed': actions})

        assert [action['template_id'] for action in changed['on_completed']] == [template_id] * 2

    run(test)


STALE = replace(
    a_template('stale'),
    list_id='nowhere',
    assignee=FixedAssignee('gone'),
    on_completed=(CreateAction('deleted', ScheduleDue(), None),),
)
"""Names a list and a template that are gone, and a removed member."""


def test_ids_in_fields_a_patch_leaves_out_are_not_checked(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        calcify.context.database.add_template(STALE)
        before = calcify.stored(STALE.id)

        changed = await calcify.change(STALE.id, {'summary': 'Renamed'})

        assert changed == before | {'summary': 'Renamed'}

    run(test)


def test_every_action_of_a_patched_on_completed_is_checked(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        calcify.context.database.add_template(STALE)
        stored = calcify.context.database.templates()
        actions = [{'kind': 'create'}, {'kind': 'create', 'template_id': 'deleted'}]

        response = await calcify.client.patch(f'/api/templates/{STALE.id}', json=patch_body({'on_completed': actions}))

        assert response.status_code == 422
        assert repr('deleted') in response.json()['detail']
        await calcify.assert_nothing_happened(stored)

    run(test)


@pytest.mark.parametrize(('body', 'unknown'), UNKNOWN_IDS)
def test_a_patch_with_an_unknown_id_is_refused(run: Callable[[Test], None], body: dict[str, Any], unknown: str):
    async def test(calcify: Calcify):
        response = await calcify.client.patch(f'/api/templates/{EMPTY.id}', json=patch_body(body))

        assert response.status_code == 422
        assert repr(unknown) in response.json()['detail']
        await calcify.assert_nothing_happened()

    run(test)


@pytest.mark.parametrize(('schedule', 'detail'), REFUSED_SCHEDULES)
def test_a_patch_with_a_refused_schedule_changes_nothing(
    run: Callable[[Test], None], schedule: dict[str, Any], detail: str
):
    async def test(calcify: Calcify):
        body = patch_body({'summary': 'Renamed', 'schedule': schedule})

        response = await calcify.client.patch(f'/api/templates/{EMPTY.id}', json=body)

        assert (response.status_code, response.json()) == (422, {'detail': detail})
        await calcify.assert_nothing_happened()

    run(test)


@pytest.mark.parametrize(
    ('template_id', 'body', 'status'),
    [
        pytest.param('nothing', {'colour': 'red'}, 422, id='unknown template, wrong shape'),
        pytest.param('nothing', {'list_id': 'nowhere'}, 404, id='unknown template and list'),
        pytest.param('nothing', {'schedule': calendar('FREQ=HOURLY')}, 404, id='unknown template, refused schedule'),
        pytest.param(EMPTY.id, {'summary': '  '}, 422, id='blank title'),
    ],
)
def test_the_order_of_refusals(run: Callable[[Test], None], template_id: str, body: dict[str, Any], status: int):
    async def test(calcify: Calcify):
        response = await calcify.client.patch(f'/api/templates/{template_id}', json=patch_body(body))

        assert response.status_code == status
        await calcify.assert_nothing_happened()

    run(test)


def test_a_deleted_template_is_gone(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        created = await calcify.create(EVERY_FIELD)

        response = await calcify.client.delete(f'/api/templates/{created["id"]}')

        assert response.status_code == 204
        assert await calcify.stream.event() == Event('template.removed', created)
        async with calcify.client.stream('GET', '/api/events') as later:
            snapshot = await EventStream(later).event()
            assert [template['id'] for template in snapshot.data['templates']] == [EMPTY.id]
        assert (await calcify.client.delete(f'/api/templates/{created["id"]}')).status_code == 404
        await calcify.assert_nothing_happened()

    run(test)


def test_deleting_a_template_leaves_what_names_it(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        other = await calcify.create(MINIMAL | {'on_completed': [{'kind': 'create', 'template_id': EMPTY.id}]})
        task = replace(every_field_task(CHORES.id, 'held', ''), template_id=EMPTY.id)
        _ = await calcify.context.writer.create(task)
        held = await calcify.stream.event()
        assert (held.name, held.data['template_id']) == ('task.upserted', EMPTY.id)

        response = await calcify.client.delete(f'/api/templates/{EMPTY.id}')

        assert response.status_code == 204
        assert (await calcify.stream.event()).name == 'template.removed'
        assert calcify.stored(other['id']) == other
        async with calcify.client.stream('GET', '/api/events') as later:
            snapshot = await EventStream(later).event()
            assert snapshot.data['tasks'] == [held.data]

    run(test)


@pytest.mark.parametrize(
    ('method', 'path', 'body'),
    [
        pytest.param('POST', '/api/templates', MINIMAL, id='create'),
        pytest.param('POST', '/api/templates', {'summary': 1, 'colour': 'red'}, id='create, wrong shape'),
        pytest.param('PATCH', f'/api/templates/{EMPTY.id}', patch_body({'summary': 'Renamed'}), id='change'),
        pytest.param('DELETE', f'/api/templates/{EMPTY.id}', None, id='delete'),
    ],
)
def test_a_template_route_needs_a_session(attached: Context, method: str, path: str, body: dict[str, Any] | None):
    attached.database.add_template(EMPTY)

    response = TestClient(app).request(method, path, json=body)

    assert response.status_code == 401
    assert attached.database.templates() == (EMPTY,)
