"""The template routes, served by uvicorn so that an event stream can stay open beside them."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from typing import Any
from uuid import UUID

import httpx2
import pytest
from fastapi.testclient import TestClient

from calcify.api import Context, attach
from calcify.api.wire import wire_template
from calcify.app import app
from calcify.db import Identity
from calcify.model.templates import CalendarSchedule, InvalidSchedule
from calcify.state import load_state
from tests.state.helpers import CHORES, ERRANDS
from tests.support.api import a_template, session_cookie, sign_in
from tests.support.event_stream import Event, EventStream, serving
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
    'on_completed': [],
    'settings': {'apply_edits_to_open_instances': True},
}

EVERY_FIELD: dict[str, Any] = {
    'summary': 'Start dishwasher',
    'description': 'Use a tablet',
    'priority': 3,
    'categories': ['kitchen', 'evening'],
    'alarm': {'before_due': 'PT15M'},
    'list_id': CHORES.id,
    'schedule': {'kind': 'calendar', 'pattern': 'FREQ=DAILY', 'starts': '2027-01-02', 'time': '19:30:00'},
    'on_completed': [
        {
            'kind': 'create',
            'template_id': EMPTY.id,
            'due': {'kind': 'offset', 'offset': 'PT4H'},
            'list_id': ERRANDS.id,
            'assignee': {'kind': 'fixed', 'member': 'dan'},
        },
        {
            'kind': 'create',
            'template_id': EMPTY.id,
            'due': {'kind': 'schedule'},
            'list_id': None,
            'assignee': {'kind': 'rotation', 'members': ['sam', 'dan']},
        },
        {
            'kind': 'create',
            'template_id': EMPTY.id,
            'due': {'kind': 'schedule'},
            'list_id': None,
            'assignee': {'kind': 'nobody'},
        },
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
    'settings': {'apply_edits_to_open_instances': False},
}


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
        response = await self.client.post('/templates', json=body)
        assert response.status_code == 201
        created = response.json()
        assert self.stored(created['id']) == created
        assert await self.stream.event() == Event('template.upserted', created)
        return created

    async def assert_nothing_happened(self):
        """Nothing was stored beside ``EMPTY``, and the next event is that of a change made now."""
        assert self.context.database.templates() == (EMPTY,)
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
                client.stream('GET', '/events') as response,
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
        {'kind': 'calendar', 'pattern': 'FREQ=WEEKLY;BYDAY=TU', 'starts': '2027-01-05', 'time': None},
        {'kind': 'none'},
    ],
)
def test_each_schedule_is_kept(run: Callable[[Test], None], schedule: dict[str, Any]):
    async def test(calcify: Calcify):
        assert (await calcify.create(MINIMAL | {'schedule': schedule}))['schedule'] == schedule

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
    ('body', 'unknown'),
    [
        pytest.param({'list_id': 'nowhere'}, 'nowhere', id='list'),
        pytest.param({'on_completed': [{'kind': 'create', 'list_id': 'nowhere'}]}, 'nowhere', id='action list'),
        pytest.param({'on_completed': [{'kind': 'create', 'template_id': 'nothing'}]}, 'nothing', id='template'),
        pytest.param(
            {'on_completed': [{'kind': 'create', 'assignee': {'kind': 'fixed', 'member': 'nobody'}}]},
            'nobody',
            id='fixed member',
        ),
        pytest.param(
            {'on_completed': [{'kind': 'create', 'assignee': {'kind': 'rotation', 'members': ['dan', 'nobody']}}]},
            'nobody',
            id='rotation member',
        ),
        pytest.param(
            {'on_completed': [{'kind': 'update', 'changes': {'assignee': 'nobody'}}]}, 'nobody', id='update assignee'
        ),
        pytest.param(
            {'on_completed': [{'kind': 'create', 'assignee': {'kind': 'fixed', 'member': 'gone'}}]},
            'gone',
            id='removed member',
        ),
    ],
)
def test_an_unknown_id_is_refused(run: Callable[[Test], None], body: dict[str, Any], unknown: str):
    async def test(calcify: Calcify):
        response = await calcify.client.post('/templates', json=MINIMAL | body)

        assert response.status_code == 422
        assert repr(unknown) in response.json()['detail']
        await calcify.assert_nothing_happened()

    run(test)


def test_a_schedule_that_gives_no_due_dates_is_refused(run: Callable[[Test], None], monkeypatch: pytest.MonkeyPatch):
    def refuse(_schedule: CalendarSchedule, *_fields: object):
        raise InvalidSchedule('never due')

    monkeypatch.setattr(CalendarSchedule, '__init__', refuse)

    async def test(calcify: Calcify):
        response = await calcify.client.post('/templates', json=EVERY_FIELD)

        assert (response.status_code, response.json()) == (422, {'detail': 'never due'})
        await calcify.assert_nothing_happened()

    run(test)


def test_a_blank_title_is_refused(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        response = await calcify.client.post('/templates', json=MINIMAL | {'summary': '  '})

        assert response.status_code == 422
        await calcify.assert_nothing_happened()

    run(test)


@pytest.mark.parametrize('body', [MINIMAL, {'summary': 1, 'colour': 'red'}], ids=['well formed', 'wrong shape'])
def test_creating_a_template_needs_a_session(attached: Context, body: dict[str, Any]):
    response = TestClient(app).post('/templates', json=body)

    assert response.status_code == 401
    assert attached.database.templates() == ()
