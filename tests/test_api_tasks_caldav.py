"""The task routes, over a local copy of a real CalDAV server."""

import asyncio
from collections.abc import AsyncGenerator, Iterator
from contextlib import asynccontextmanager

import httpx2
import pytest

from calcify.api import Context
from calcify.model.ports import WritableTaskStore
from calcify.store import open_store
from tests.support.account import TIMEZONE, account_config
from tests.support.api import EVERY_FIELD, every_field_task, serving_tasks
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import (
    dav_client,
    etag,
    make_calendar,
    object_lines,
    objects_by_uid,
    put_object,
    vtodo,
)

LIMIT = 60
"""Seconds for a whole test. Generous, so that a slow server can't fail it."""

TASKS = '/api/lists/chores/tasks'


@pytest.fixture
def client(caldav_server: CalDavAccount) -> Iterator[httpx2.Client]:
    """Another client of the test's account."""
    with dav_client(caldav_server) as client:
        yield client


@pytest.fixture
def chores(client: httpx2.Client) -> str:
    """The URL of the list `chores`."""
    return make_calendar(client, 'chores')


@asynccontextmanager
async def _serving(
    context: Context, account: CalDavAccount
) -> AsyncGenerator[tuple[httpx2.AsyncClient, WritableTaskStore]]:
    async with asyncio.timeout(LIMIT), open_store(account_config(account), TIMEZONE) as store:
        async with serving_tasks(context, store) as (calcify, _):
            yield calcify, store


@pytest.mark.parametrize(
    'fields',
    [{'alarm': {}}, {'due': '2101-01-01'}, {'due': '9999-12-31T23:00:00-12:00'}],
    ids=['alarm without a due date', 'far-off due', 'due with no UTC form'],
)
def test_an_unwritable_task_is_refused_and_not_stored(
    attached: Context, caldav_server: CalDavAccount, client: httpx2.Client, chores: str, fields: dict[str, object]
):
    async def run():
        async with _serving(attached, caldav_server) as (calcify, _):
            response = await calcify.post(TASKS, json={'summary': 'Bins', **fields})

            assert response.status_code == 422
            assert objects_by_uid(client, chores) == {}

    asyncio.run(run())


def test_the_etag_returned_is_the_servers(
    attached: Context, caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    async def run():
        async with _serving(attached, caldav_server) as (calcify, _):
            response = await calcify.post(TASKS, json={'summary': 'Bins', 'due': '2027-01-02T09:30:00Z'})

            assert response.status_code == 201
            url = objects_by_uid(client, chores)[response.json()['uid']]
            assert response.json()['etag'] == etag(client, url)

    asyncio.run(run())


def _seed_water(client: httpx2.Client, chores: str, *lines: str, trigger: str = '-PT5M') -> str:
    """The URL of the task `water`, which has an alarm, a line calcify doesn't model, and `lines`."""
    url = f'{chores}water.ics'
    alarm = ('BEGIN:VALARM', 'ACTION:DISPLAY', 'DESCRIPTION:Due', f'TRIGGER;RELATED=END:{trigger}', 'END:VALARM')
    put_object(client, url, vtodo('water', 'SUMMARY:Water', 'DUE:20270105T090000Z', 'X-OTHER:kept', *lines, *alarm))
    return url


def test_an_edit_the_server_cannot_hold_leaves_the_object(
    attached: Context, caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    url = _seed_water(client, chores)
    before = object_lines(client, url)

    async def run():
        async with _serving(attached, caldav_server) as (calcify, _):
            headers = {'If-Match': etag(client, url)}

            refused = await calcify.patch(f'{TASKS}/water', json={'due': None}, headers=headers)

            assert refused.status_code == 422
            assert object_lines(client, url) == before

    asyncio.run(run())


def test_a_summary_edit_keeps_the_unmodeled_line_and_returns_the_servers_etag(
    attached: Context, caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    url = _seed_water(client, chores)

    async def run():
        async with _serving(attached, caldav_server) as (calcify, _):
            headers = {'If-Match': etag(client, url)}

            edited = await calcify.patch(f'{TASKS}/water', json={'summary': 'Water the ferns'}, headers=headers)

            assert edited.status_code == 200
            assert edited.json()['etag'] == etag(client, url)
            lines = object_lines(client, url)
            assert 'SUMMARY:Water the ferns' in lines
            assert 'X-OTHER:kept' in lines

    asyncio.run(run())


def test_completing_and_reopening_write_and_clear_the_completion(
    attached: Context, caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    url = f'{chores}bins.ics'
    put_object(client, url, vtodo('bins', 'SUMMARY:Bins', 'X-CALCIFY-ASSIGNEE:dan', 'X-OTHER:kept'))
    kept = {'X-CALCIFY-ASSIGNEE:dan', 'X-OTHER:kept'}

    async def run():
        async with _serving(attached, caldav_server) as (calcify, _):
            completed = await calcify.post(f'{TASKS}/bins/complete')

            assert completed.status_code == 200
            completed_etag = completed.json()['etag']
            assert completed_etag == etag(client, url)
            lines = object_lines(client, url)
            assert 'STATUS:COMPLETED' in lines
            assert any(line.startswith('COMPLETED') for line in lines)
            assert kept <= set(lines)

            reopened = await calcify.post(f'{TASKS}/bins/reopen', headers={'If-Match': completed_etag})

            assert reopened.status_code == 200
            assert reopened.json()['etag'] == etag(client, url)
            lines = object_lines(client, url)
            assert 'STATUS:COMPLETED' not in lines
            assert not any(line.startswith('COMPLETED') for line in lines)
            assert kept <= set(lines)

            again = await calcify.post(f'{TASKS}/bins/reopen', headers={'If-Match': completed_etag})

            assert again.status_code == 412

    asyncio.run(run())


def test_the_state_and_reason_stay_on_the_server_until_unblocked(
    attached: Context, caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    url = f'{chores}bins.ics'
    put_object(client, url, vtodo('bins', 'SUMMARY:Bins', 'X-OTHER:kept'))
    written = {'X-CALCIFY-STATE:blocked', 'COMMENT:No bags'}

    async def run():
        async with _serving(attached, caldav_server) as (calcify, _):
            blocked = await calcify.patch(
                f'{TASKS}/bins',
                json={'state': 'blocked', 'blocked_reason': 'No bags'},
                headers={'If-Match': etag(client, url)},
            )

            assert blocked.status_code == 200
            assert written | {'X-OTHER:kept'} <= set(object_lines(client, url))

            completed = await calcify.post(f'{TASKS}/bins/complete')

            assert completed.status_code == 200
            assert written | {'X-OTHER:kept'} <= set(object_lines(client, url))

            reopened = await calcify.post(f'{TASKS}/bins/reopen', headers={'If-Match': completed.json()['etag']})

            assert reopened.status_code == 200
            assert written | {'X-OTHER:kept'} <= set(object_lines(client, url))

            unblocked = await calcify.patch(
                f'{TASKS}/bins', json={'state': None}, headers={'If-Match': reopened.json()['etag']}
            )

            assert unblocked.status_code == 200
            assert unblocked.json()['etag'] == etag(client, url)
            lines = object_lines(client, url)
            assert not [line for line in lines if line.startswith(('X-CALCIFY-STATE', 'COMMENT'))]
            assert 'X-OTHER:kept' in lines

    asyncio.run(run())


def test_postponing_moves_due_and_start_and_keeps_the_rest(
    attached: Context, caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    url = _seed_water(client, chores, 'DTSTART:20270105T090000Z')

    async def run():
        async with _serving(attached, caldav_server) as (calcify, _):
            response = await calcify.post(f'{TASKS}/water/postpone', json={'due': '2027-01-12T09:00:00Z'})

            assert response.status_code == 200
            assert response.json()['etag'] == etag(client, url)
            lines = object_lines(client, url)
            assert {
                'DUE:20270112T090000Z',
                'DTSTART:20270112T090000Z',
                'TRIGGER;RELATED=END:-PT5M',
                'X-OTHER:kept',
            } <= set(lines)

    asyncio.run(run())


LOS_ANGELES = (
    'BEGIN:VTIMEZONE',
    'TZID:America/Los_Angeles',
    'BEGIN:DAYLIGHT',
    'DTSTART:20070311T020000',
    'RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU',
    'TZOFFSETFROM:-0800',
    'TZOFFSETTO:-0700',
    'END:DAYLIGHT',
    'BEGIN:STANDARD',
    'DTSTART:20071104T020000',
    'RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU',
    'TZOFFSETFROM:-0700',
    'TZOFFSETTO:-0800',
    'END:STANDARD',
    'END:VTIMEZONE',
)


def test_postponing_to_a_day_keeps_the_times_and_zone_another_client_wrote(
    attached: Context, caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    url = f'{chores}water.ics'
    alarm = ('BEGIN:VALARM', 'ACTION:DISPLAY', 'DESCRIPTION:Due', 'TRIGGER;RELATED=END:-PT5M', 'END:VALARM')
    times = (f'{name};TZID=America/Los_Angeles:20350110T090000' for name in ('DUE', 'DTSTART'))
    put_object(client, url, [*LOS_ANGELES, *vtodo('water', 'SUMMARY:Water', *times, *alarm)])

    async def run():
        async with _serving(attached, caldav_server) as (calcify, _):
            response = await calcify.post(f'{TASKS}/water/postpone', json={'due': '2035-01-15'})

            assert response.status_code == 200
            assert response.json()['etag'] == etag(client, url)
            lines = object_lines(client, url)
            assert {
                'DUE;TZID=America/Los_Angeles:20350115T090000',
                'DTSTART;TZID=America/Los_Angeles:20350115T090000',
            } <= set(lines)
            written = lines[lines.index('BEGIN:VALARM') : lines.index('END:VALARM') + 1]
            assert sorted(written) == sorted(alarm)

    asyncio.run(run())


def test_a_postponement_the_alarm_cannot_follow_leaves_the_object(
    attached: Context, caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    url = _seed_water(client, chores, trigger='-P400D')
    before = object_lines(client, url)

    async def run():
        async with _serving(attached, caldav_server) as (calcify, _):
            # a due date that can be written, less than 400 days after the first one that can
            response = await calcify.post(f'{TASKS}/water/postpone', json={'due': '0001-06-01T12:00:00Z'})

            assert response.status_code == 422
            assert 'alarm' in response.json()['detail']
            assert object_lines(client, url) == before

    asyncio.run(run())


def test_every_field_survives_the_server(
    attached: Context, caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    async def run():
        async with _serving(attached, caldav_server) as (calcify, store):
            response = await calcify.post(TASKS, json=EVERY_FIELD)

            assert response.status_code == 201
            written = response.json()
            (loaded,) = (await store.load('chores')).tasks
            assert loaded == every_field_task('chores', written['uid'], written['etag'])
            lines = object_lines(client, objects_by_uid(client, chores)[written['uid']])
            assert lines.count('BEGIN:VALARM') == 1
            assert 'X-CALCIFY-ASSIGNEE:dan' in lines

    asyncio.run(run())
