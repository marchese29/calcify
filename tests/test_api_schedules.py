"""``POST /api/schedules/preview``. A request without a session is covered with every route's."""

import asyncio
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from calcify.api import Context
from calcify.app import app
from tests.support.api import a_template, session_cookie, sign_in
from tests.support.event_stream import EventStream, serving

URL = '/api/schedules/preview'

BODY: dict[str, Any] = {
    'schedule': {'kind': 'calendar', 'pattern': 'FREQ=MONTHLY;BYMONTHDAY=31', 'starts': '2035-01-01'}
    | {'weekend': 'before'},
    'due_rule': {'kind': 'window', 'length': 'P7D'},
    'day': '2035-01-01',
}


def test_the_dates_are_given_in_order(signed_in: TestClient):
    response = signed_in.post(URL, json=BODY)

    assert response.status_code == 200
    assert response.json() == [
        {'schedule_date': '2035-01-31', 'due': '2035-02-07'},
        {'schedule_date': '2035-02-28', 'due': '2035-03-07'},
        {'schedule_date': '2035-03-30', 'due': '2035-04-06'},
        {'schedule_date': '2035-04-30', 'due': '2035-05-07'},
        {'schedule_date': '2035-05-31', 'due': '2035-06-07'},
    ]


@pytest.mark.parametrize(
    ('due_rule', 'due'),
    [({'kind': 'same_day'}, '2035-01-05T09:00:00-08:00'), ({'kind': 'no_deadline'}, None)],
    ids=['at a time', 'none'],
)
def test_a_due_date_has_an_offset_or_is_null(signed_in: TestClient, due_rule: dict[str, str], due: str | None):
    schedule = {'kind': 'after_completion', 'interval': 'P1D', 'time': '09:00'}

    response = signed_in.post(URL, json={'schedule': schedule, 'due_rule': due_rule, 'day': '2035-01-05'})

    assert response.json()[0] == {'schedule_date': '2035-01-05', 'due': due}


@pytest.mark.parametrize(
    'body',
    [
        BODY | {'schedule': {'kind': 'calendar', 'pattern': 'FREQ=HOURLY'}},
        # the 1st after this is past the years a first date can be in
        BODY | {'schedule': {'kind': 'calendar', 'pattern': 'FREQ=MONTHLY;BYMONTHDAY=1'}, 'day': '2199-12-31'},
        BODY | {'due_rule': {'kind': 'window', 'length': 'P0D'}},
        {name: value for name, value in BODY.items() if name != 'schedule'},
        {name: value for name, value in BODY.items() if name != 'due_rule'},
        {name: value for name, value in BODY.items() if name != 'day'},
        BODY | {'count': 3},
        BODY | {'day': '1899-12-31'},
        BODY | {'day': '2200-01-01'},
    ],
    ids=[
        'a pattern a template is refused',
        'no first date to give',
        'an empty window',
        'no schedule',
        'no due rule',
        'no day',
        'an unknown field',
        'a day too early',
        'a day too late',
    ],
)
def test_a_body_that_cannot_be_previewed_is_refused(signed_in: TestClient, body: dict[str, Any]):
    assert signed_in.post(URL, json=body).status_code == 422


@pytest.mark.parametrize('day', ['1900-01-01', '2199-12-31'])
def test_the_first_and_last_day_are_taken(signed_in: TestClient, day: str):
    body = {'schedule': {'kind': 'none'}, 'due_rule': {'kind': 'same_day'}, 'day': day}

    response = signed_in.post(URL, json=body)

    assert response.json() == [{'schedule_date': day, 'due': day}]


def test_a_preview_stores_nothing_and_sends_no_event(attached: Context):
    async def run():
        token = sign_in(attached)
        async with (
            serving(app) as url,
            httpx2.AsyncClient(base_url=url, headers=session_cookie(token), trust_env=False) as client,
            client.stream('GET', '/api/events') as events,
        ):
            stream = EventStream(events)
            assert (await stream.event()).name == 'snapshot'

            assert (await client.post(URL, json=BODY)).status_code == 200

            assert attached.database.templates() == ()
            await attached.templates.add(a_template('marker'))
            assert (await stream.event()).data['id'] == 'marker'

    asyncio.run(run())
