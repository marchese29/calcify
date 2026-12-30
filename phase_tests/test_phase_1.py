"""Phase 1: live read-only state. The steps and the seeded data are section 2 of docs/plans/phase-1/README.md."""

import asyncio
import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import urljoin

import httpx2
import pytest
from pydantic import TypeAdapter, ValidationError

from phase_tests.calcify_client import (
    Event,
    events_within,
    next_event,
    open_events,
    parse_json,
    read_events,
    request,
    sign_in,
)
from phase_tests.calcify_server import calcify_command, running_calcify
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import dav_client, delete_object, etag, make_calendar, put_object
from tests.support.identity_provider import IdentityProvider
from tests.support.process import free_port

POLL_INTERVAL_SECONDS = 10
CHANGES_ARRIVE_WITHIN_SECONDS = 15  # one poll and the time to sync, and less than two polls
_ITEMS = TypeAdapter(list[object])

NEW_YORK = [
    'BEGIN:VTIMEZONE',
    'TZID:America/New_York',
    'BEGIN:STANDARD',
    'DTSTART:19701101T020000',
    'RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU',
    'TZOFFSETFROM:-0400',
    'TZOFFSETTO:-0500',
    'END:STANDARD',
    'BEGIN:DAYLIGHT',
    'DTSTART:19700308T020000',
    'RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU',
    'TZOFFSETFROM:-0500',
    'TZOFFSETTO:-0400',
    'END:DAYLIGHT',
    'END:VTIMEZONE',
]
CALCIFY_PROPERTIES = ['X-CALCIFY-TEMPLATE:water-plants', 'X-CALCIFY-PREV:watered-before', 'X-CALCIFY-ASSIGNEE:dan']


def _vtodo(uid: str, *lines: str) -> list[str]:
    return ['BEGIN:VTODO', f'UID:{uid}', 'DTSTAMP:20261229T000000Z', *lines, 'END:VTODO']


def _store(dav: httpx2.Client, url: str, lines: list[str]) -> str:
    """Write a calendar object and return its new ETag."""
    put_object(dav, url, lines)
    return etag(dav, url)


def _task(list_id: str, uid: str, tag: str, summary: str, **fields: object) -> dict[str, object]:
    """A task as calcify sends it."""
    unset: dict[str, object] = {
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
    return unset | {'list_id': list_id, 'uid': uid, 'etag': tag, 'summary': summary} | fields


def _removed(list_id: str, uid: str, reason: str) -> Event:
    return Event('task.removed', {'list_id': list_id, 'uid': uid, 'reason': reason})


def _by_json(value: object) -> str:
    """A sort key for what calcify doesn't promise an order for."""
    return json.dumps(value, sort_keys=True)


def _by_event(event: Event) -> str:
    return _by_json([event.name, event.data])


def _in_order(snapshot: Event) -> Event:
    """A `snapshot` with its lists and tasks in one order."""
    data = dict(snapshot.data)
    for key in ('lists', 'tasks'):
        try:
            items = _ITEMS.validate_python(data.get(key))
        except ValidationError as error:
            raise AssertionError(f'no list of {key} in: {snapshot}') from error
        data[key] = sorted(items, key=_by_json)
    return replace(snapshot, data=data)


def _snapshot(member: object, tasks: list[dict[str, object]]) -> Event:
    lists = [{'id': 'chores', 'name': 'Chores'}, {'id': 'shopping', 'name': 'Groceries'}]
    return _in_order(Event('snapshot', {'members': [member], 'lists': lists, 'templates': [], 'tasks': tasks}))


@dataclass(frozen=True)
class Seeded:
    """What the steps need of the seeded data."""

    chores: str
    shopping: str
    filters_url: str
    milk_url: str
    plants_url: str
    shelves_url: str
    bins_task: dict[str, object]
    filters_task: dict[str, object]
    milk_task: dict[str, object]
    plants_task: dict[str, object]
    shelves_task: dict[str, object]
    filters: list[str]
    milk: list[str]
    plants_fields: dict[str, str]


def _seed(dav: httpx2.Client) -> Seeded:
    chores = make_calendar(dav, 'chores', name='Chores')
    shopping = make_calendar(dav, 'shopping', name='Groceries')
    archive = make_calendar(dav, 'archive', name='Archive')  # excluded by the config
    appointments = make_calendar(dav, 'appointments', component='VEVENT', name='Appointments')
    event = ['BEGIN:VEVENT', 'UID:dentist', 'DTSTAMP:20261229T000000Z', 'DTSTART:20270104T170000Z', 'END:VEVENT']
    put_object(dav, urljoin(appointments, 'dentist.ics'), event)

    bins_tag = _store(dav, urljoin(chores, 'bins.ics'), _vtodo('bins', 'SUMMARY:Take out the bins'))
    bins_task = _task('chores', 'bins', bins_tag, 'Take out the bins')

    filters_url = urljoin(chores, 'filters.ics')
    filters = ['SUMMARY:Change the filters', 'DUE;VALUE=DATE:20270105']
    filters_tag = _store(dav, filters_url, _vtodo('filters', *filters))
    filters_task = _task('chores', 'filters', filters_tag, 'Change the filters', due='2027-01-05')

    milk_url = urljoin(shopping, 'milk.ics')
    milk = ['SUMMARY:Buy milk', 'DUE;TZID=America/New_York:20270106T090000']
    milk_tag = _store(dav, milk_url, [*NEW_YORK, *_vtodo('milk', *milk)])
    milk_task = _task('shopping', 'milk', milk_tag, 'Buy milk', due='2027-01-06T09:00:00-05:00')

    plants_url = urljoin(chores, 'plants.ics')
    plants_fields = {'template_id': 'water-plants', 'prev_uid': 'watered-before', 'assignee': 'dan'}
    plants = _vtodo('plants', 'SUMMARY:Water the plants', *CALCIFY_PROPERTIES)
    plants_tag = _store(dav, plants_url, plants)
    plants_task = _task('chores', 'plants', plants_tag, 'Water the plants', **plants_fields)

    # Its file name is not its UID, so a store can't guess one from the other.
    shelves_url = urljoin(chores, '5d41402a.ics')
    shelves_tag = _store(dav, shelves_url, _vtodo('dust-shelves', 'SUMMARY:Dust the shelves'))
    shelves_task = _task('chores', 'dust-shelves', shelves_tag, 'Dust the shelves')

    completed = _vtodo('mop', 'SUMMARY:Mop the floor', 'STATUS:COMPLETED', 'COMPLETED:20261228T120000Z')
    put_object(dav, urljoin(chores, 'mop.ics'), completed)
    cancelled = _vtodo('eggs', 'SUMMARY:Buy eggs', 'STATUS:CANCELLED')
    put_object(dav, urljoin(shopping, 'eggs.ics'), cancelled)
    put_object(dav, urljoin(archive, 'attic.ics'), _vtodo('attic', 'SUMMARY:Clear the attic'))

    return Seeded(
        chores=chores,
        shopping=shopping,
        filters_url=filters_url,
        milk_url=milk_url,
        plants_url=plants_url,
        shelves_url=shelves_url,
        bins_task=bins_task,
        filters_task=filters_task,
        milk_task=milk_task,
        plants_task=plants_task,
        shelves_task=shelves_task,
        filters=filters,
        milk=milk,
        plants_fields=plants_fields,
    )


async def _phase_1(dav: httpx2.Client, public_url: str, identity_provider: IdentityProvider, seeded: Seeded):
    async with httpx2.AsyncClient(base_url=public_url, trust_env=False, timeout=10) as client:
        # 1. Nothing without a session.
        assert (await request(client, 'GET', '/me')).status_code == 401
        async with open_events(client) as response:
            assert response.status_code == 401

        # 2. Sign in.
        session = await sign_in(client, public_url, identity_provider)
        answer = await request(client, 'GET', '/me')
        assert answer.status_code == 200, answer.text
        member = parse_json(answer.text)
        match member:
            case {'id': str(member_id), 'name': identity_provider.name, **others} if not others:
                assert re.fullmatch('[a-z0-9-]+', member_id), member_id
            case _:
                raise AssertionError(f'not the member who signed in: {member}')

        # 3. The snapshot.
        async with open_events(client) as response:
            events = read_events(response)
            open_tasks = [
                seeded.bins_task,
                seeded.filters_task,
                seeded.milk_task,
                seeded.plants_task,
                seeded.shelves_task,
            ]
            assert _in_order(await next_event(events)) == _snapshot(member, open_tasks)

            # 4. Another client's writes arrive.
            edited = ['SUMMARY:Water all the plants', 'DESCRIPTION:The balcony too', *CALCIFY_PROPERTIES]
            edited_tag = _store(dav, seeded.plants_url, _vtodo('plants', *edited))
            edited_task = _task(
                'chores',
                'plants',
                edited_tag,
                'Water all the plants',
                description='The balcony too',
                **seeded.plants_fields,
            )
            kettle = _vtodo('kettle', 'SUMMARY:Descale the kettle')
            kettle_tag = _store(dav, urljoin(seeded.shopping, 'kettle.ics'), kettle)
            kettle_task = _task('shopping', 'kettle', kettle_tag, 'Descale the kettle')
            done = [*seeded.filters, 'STATUS:COMPLETED', 'COMPLETED:20261229T120000Z']
            put_object(dav, seeded.filters_url, _vtodo('filters', *done))
            put_object(dav, seeded.milk_url, [*NEW_YORK, *_vtodo('milk', *seeded.milk, 'STATUS:CANCELLED')])
            delete_object(dav, seeded.shelves_url)

            received = await events_within(events, CHANGES_ARRIVE_WITHIN_SECONDS)

        expected = [
            Event('task.upserted', edited_task),
            Event('task.upserted', kettle_task),
            _removed('chores', 'filters', 'completed'),
            _removed('shopping', 'milk', 'skipped'),
            _removed('chores', 'dust-shelves', 'deleted'),
        ]
        assert sorted(received, key=_by_event) == sorted(expected, key=_by_event)

        # 5. A new connection starts from the state after those writes.
        async with open_events(client) as response:
            snapshot = await next_event(read_events(response))
        assert _in_order(snapshot) == _snapshot(member, [seeded.bins_task, edited_task, kettle_task])

        # 6. Sign out.
        assert (await request(client, 'POST', '/auth/logout')).status_code == 204
        assert (await request(client, 'GET', '/me', headers={'Cookie': session})).status_code == 401


@pytest.mark.xfail(strict=True, raises=AssertionError, reason='phase 1 is not finished')
def test_phase_1(caldav_server: CalDavAccount, identity_provider: IdentityProvider, tmp_path: Path):
    port = free_port()
    public_url = f'http://127.0.0.1:{port}'
    config = tmp_path / 'calcify.toml'
    # A JSON string or list of strings is written the same way in TOML.
    _ = config.write_text(f"""\
database = {json.dumps(str(tmp_path / 'calcify.db'))}
public_url = "{public_url}"
timezone = "America/Los_Angeles"

[caldav]
url = {json.dumps(caldav_server.url)}
username = {json.dumps(caldav_server.username)}
password = {json.dumps(caldav_server.password)}
exclude_lists = ["archive"]
poll_interval_seconds = {POLL_INTERVAL_SECONDS}

[oidc]
issuer = "{identity_provider.issuer}"
client_id = "{identity_provider.client_id}"
client_secret = "{identity_provider.client_secret}"
""")

    with dav_client(caldav_server) as dav:
        # Seeded before calcify starts.
        seeded = _seed(dav)
        with running_calcify(calcify_command(port), f'{public_url}/', config):
            asyncio.run(_phase_1(dav, public_url, identity_provider, seeded))
