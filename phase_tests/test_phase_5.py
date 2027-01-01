"""Phase 5: server features for the web client. The set-up and the steps are section 2 of docs/plans/phase-5/README.md.

One test for each epic after the contract. None sends a field that a later epic adds or takes away, or depends on a
default that a later epic changes.
"""

import asyncio
from collections.abc import AsyncGenerator, Callable, Iterator
from contextlib import AbstractContextManager, asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx2
import pytest
from pydantic import BaseModel

from phase_tests.calcify_client import (
    EVENT_WITHIN_SECONDS,
    JSON_ARRAY,
    Event,
    EventTask,
    Lists,
    Streams,
    assert_upserted,
    call,
    complete_task,
    deadline_in,
    held_tasks,
    instant,
    make_instance,
    new_template,
    next_event,
    next_event_by,
    next_upserted,
    on_both,
    on_both_by,
    open_events,
    parse_as,
    parse_json,
    read_events,
    request,
    save_template,
    sign_in_member,
    start_instance,
    status_of,
    task_lines,
    task_removed,
    written,
)
from phase_tests.calcify_server import calcify_command, running_calcify, write_config
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import dav_client, make_calendar, todo_properties
from tests.support.identity_provider import DANA, SAM, IdentityProvider
from tests.support.process import free_port

POLL_INTERVAL_SECONDS = 15
TIMEZONE = ZoneInfo('America/Los_Angeles')  # as `write_config` sets it
TUESDAYS: dict[str, object] = {'kind': 'calendar', 'pattern': 'FREQ=WEEKLY;BYDAY=TU', 'starts': '2035-01-02'}


@dataclass(frozen=True)
class _Setup:
    """A CalDAV account with the lists `home` and `kitchen`, and calcify ready to run against it."""

    public_url: str
    identity_provider: IdentityProvider
    dav: httpx2.Client
    lists: Lists
    calcify: Callable[[], AbstractContextManager[None]]

    def client(self) -> httpx2.AsyncClient:
        """A new client of calcify, with no session."""
        return httpx2.AsyncClient(base_url=self.public_url, trust_env=False, timeout=10)


@pytest.fixture
def setup(caldav_server: CalDavAccount, identity_provider: IdentityProvider, tmp_path: Path) -> Iterator[_Setup]:
    port = free_port()
    public_url = f'http://127.0.0.1:{port}'
    config = tmp_path / 'calcify.toml'
    write_config(
        config,
        database=tmp_path / 'calcify.db',
        public_url=public_url,
        caldav=caldav_server,
        identity_provider=identity_provider,
        poll_interval_seconds=POLL_INTERVAL_SECONDS,
        admin='dana',
    )
    with dav_client(caldav_server) as dav:
        lists = {
            'home': make_calendar(dav, 'home', name='Home'),
            'kitchen': make_calendar(dav, 'kitchen', name='Kitchen'),
        }
        calcify = partial(running_calcify, calcify_command(port), f'{public_url}/', config)
        yield _Setup(public_url, identity_provider, dav, lists, calcify)


@dataclass(frozen=True)
class _Household:
    """A (`dana`, the admin) and B (`sam`), signed in, each with an event stream open past its snapshot."""

    a: httpx2.AsyncClient
    b: httpx2.AsyncClient
    a_id: str
    b_id: str
    streams: Streams
    snapshots: tuple[Event, Event]


@asynccontextmanager
async def _household(setup: _Setup) -> AsyncGenerator[_Household]:
    async with setup.client() as a, setup.client() as b:
        a_id, _ = await sign_in_member(a, setup.identity_provider, DANA)
        b_id, _ = await sign_in_member(b, setup.identity_provider, SAM)
        async with open_events(a) as a_response, open_events(b) as b_response:
            streams = (read_events(a_response), read_events(b_response))
            snapshots = (await next_event(streams[0]), await next_event(streams[1]))
            assert [snapshot.name for snapshot in snapshots] == ['snapshot', 'snapshot'], snapshots
            yield _Household(a, b, a_id, b_id, streams, snapshots)


async def _one_off(client: httpx2.AsyncClient, streams: Streams, wait: str, **body: object) -> tuple[str, str]:
    """Make a one-off task in `home`, whose event must be the next, and give its UID and ETag."""
    answer = await call(client, 'POST', '/api/lists/home/tasks', 201, body)
    deadline = deadline_in(EVENT_WITHIN_SECONDS)
    uid, tag = written(answer, 'home')
    _ = await next_upserted(streams, f'{wait}: the one-off task', deadline, uid=uid, etag=tag, template_id=None)
    return uid, tag


async def _skip(
    client: httpx2.AsyncClient, streams: Streams, wait: str, uid: str, **following: object
) -> tuple[str, EventTask]:
    """Skip a task in `home`, and give its new ETag and the instance that follows it, with the `following` fields."""
    answer = await call(client, 'POST', f'/api/lists/home/tasks/{uid}/skip', 200)
    deadline = deadline_in(EVENT_WITHIN_SECONDS)
    match parse_json(answer.text):
        case {'list_id': 'home', 'uid': str(skipped), 'etag': str(tag), 'next': next_task, **others} if (
            skipped == uid and not others
        ):
            pass
        case body:
            raise AssertionError(f'{wait}: not the result of skipping {uid}: {body}')
    task, event = await next_upserted(
        streams, f'{wait}: the next instance', deadline, list_id='home', prev_uid=uid, **following
    )
    assert next_task == event.data, f'{wait}: next is {next_task}, and the event has {event}'
    removed = await on_both_by(streams, f'{wait}: task.removed', deadline)
    assert removed == task_removed('home', uid, 'skipped'), removed
    return tag, task


def _is_html(answer: httpx2.Response) -> bool:
    return answer.headers.get('content-type', '').startswith('text/html')


# Every call of design 7.1 to 7.3.
_CALLS = [
    ('GET', '/events'),
    ('POST', '/lists/home/tasks'),
    ('PATCH', '/lists/home/tasks/some-uid'),
    ('POST', '/lists/home/tasks/some-uid/complete'),
    ('POST', '/lists/home/tasks/some-uid/reopen'),
    ('POST', '/lists/home/tasks/some-uid/postpone'),
    ('POST', '/lists/home/tasks/some-uid/skip'),
    ('POST', '/lists/home/tasks/some-uid/unskip'),
    ('DELETE', '/lists/home/tasks/some-uid'),
    ('POST', '/templates'),
    ('PATCH', '/templates/some-id'),
    ('DELETE', '/templates/some-id'),
    ('POST', '/templates/some-id/instances'),
    ('GET', '/tasks/finished'),
    ('GET', '/lists/home/tasks/some-uid/history'),
    ('POST', '/schedules/preview'),
    ('GET', '/me'),
    ('GET', '/status'),
    ('GET', '/members'),
    ('PATCH', '/members/some-id'),
    ('DELETE', '/members/some-id'),
]


async def _admin(client: httpx2.AsyncClient) -> bool:
    answer = await call(client, 'GET', '/api/me', 200)
    match parse_json(answer.text):
        case {'admin': bool(admin)}:
            return admin
        case body:
            raise AssertionError(f'/api/me does not say whether the member is the admin: {body}')


async def _hosting(setup: _Setup):
    with setup.calcify():
        async with setup.client() as anyone:
            # 1. The front end.
            index = await request(anyone, 'GET', '/')
            assert index.status_code == 200 and _is_html(index), f'GET / gave {index.status_code}: {index.text}'
            page = await request(anyone, 'GET', '/chores/some-id')
            assert (page.status_code, page.text) == (200, index.text), f'{page.status_code}: {page.text}'
            missing = await request(anyone, 'GET', '/api/no-such-call')
            assert missing.status_code == 404 and not _is_html(missing), f'{missing.status_code}: {missing.text}'

            # 2. Every call is under /api.
            for method, path in _CALLS:
                _ = await call(anyone, method, f'/api{path}', 401)
            page = await request(anyone, 'GET', '/events')
            assert (page.status_code, page.text) == (200, index.text), f'{page.status_code}: {page.text}'

            # 3. A sign-in that fails.
            refused = await call(anyone, 'GET', '/auth/oidc/callback', 302)
            location = refused.headers.get('location')
            assert location is not None and urlsplit(location).path == '/sign-in-failed.html', refused.headers
            failed = await request(anyone, 'GET', location)
            assert failed.status_code == 200 and _is_html(failed), f'{failed.status_code}: {failed.text}'
            assert failed.text != index.text, f'{failed.status_code}: {failed.text}'
            assert '/auth/login' in failed.text, f'{failed.status_code}: {failed.text}'

        # 4. Who is signed in.
        async with _household(setup) as house:
            assert await _admin(house.a) is True
            assert await _admin(house.b) is False
            for snapshot in house.snapshots:
                assert snapshot.data.get('timezone') == 'America/Los_Angeles', snapshot


async def _patch(
    client: httpx2.AsyncClient,
    streams: Streams,
    wait: str,
    uid: str,
    tag: str,
    body: dict[str, object],
    **fields: object,
) -> str:
    """Change a task in `home`, and give its new ETag. Both streams must get it with these fields."""
    answer = await call(client, 'PATCH', f'/api/lists/home/tasks/{uid}', 200, body, tag)
    deadline = deadline_in(EVENT_WITHIN_SECONDS)
    _, new_tag = written(answer, 'home')
    _ = await next_upserted(streams, wait, deadline, uid=uid, etag=new_tag, **fields)
    return new_tag


async def _task_states(setup: _Setup):
    with setup.calcify():
        async with _household(setup) as house:
            a, b, streams = house.a, house.b, house.streams

            # 1. Start.
            soap, tag = await _one_off(a, streams, 'step 1', summary='Buy soap')
            start: dict[str, object] = {'state': 'in-progress'}
            tag = await _patch(a, streams, 'step 1: the started task', soap, tag, start, state='in-progress')
            properties = todo_properties(task_lines(setup.dav, setup.lists, 'home', soap))
            assert properties.get('X-CALCIFY-STATE') == 'in-progress', properties
            assert status_of(properties) != 'IN-PROCESS', properties

            # 2. Block.
            reason = 'Waiting for a part, due Friday'
            block: dict[str, object] = {'state': 'blocked', 'blocked_reason': reason}
            tag = await _patch(
                b, streams, 'step 2: the blocked task', soap, tag, block, state='blocked', blocked_reason=reason
            )
            lines = task_lines(setup.dav, setup.lists, 'home', soap)
            comments = [line for line in lines if line.startswith(('COMMENT:', 'COMMENT;'))]
            assert len(comments) == 1, lines
            assert todo_properties(lines).get('COMMENT') == 'Waiting for a part\\, due Friday', lines

            # 3. Complete and reopen.
            answer = await call(a, 'POST', f'/api/lists/home/tasks/{soap}/complete', 200)
            deadline = deadline_in(EVENT_WITHIN_SECONDS)
            _, tag = written(answer, 'home')
            event = await on_both_by(streams, 'step 3: task.removed', deadline)
            assert event == task_removed('home', soap, 'completed'), event
            answer = await call(a, 'POST', f'/api/lists/home/tasks/{soap}/reopen', 200, if_match=tag)
            deadline = deadline_in(EVENT_WITHIN_SECONDS)
            _, tag = written(answer, 'home')
            _ = await next_upserted(
                streams,
                'step 3: the reopened task',
                deadline,
                uid=soap,
                etag=tag,
                status='NEEDS-ACTION',
                state='blocked',
                blocked_reason=reason,
            )

            # 4. Unblock.
            unblock: dict[str, object] = {'state': None}
            _ = await _patch(
                b, streams, 'step 4: the unblocked task', soap, tag, unblock, state=None, blocked_reason=None
            )
            properties = todo_properties(task_lines(setup.dav, setup.lists, 'home', soap))
            assert not {'X-CALCIFY-STATE', 'COMMENT'} & properties.keys(), properties

            # 5. Skip.
            bins = await new_template(
                a,
                streams,
                'step 5: Bins out',
                {'summary': 'Bins out', 'list_id': 'home', 'schedule': TUESDAYS, 'on_completed': [{'kind': 'create'}]},
            )
            t1, event = await start_instance(a, streams, 'step 5', bins.id)
            assert_upserted(event, due='2035-01-02')
            skipped_tag, t2 = await _skip(a, streams, 'step 5', t1, template_id=bins.id, due='2035-01-09')

            # 6. Take the skip back.
            answer = await call(b, 'POST', f'/api/lists/home/tasks/{t1}/unskip', 200, if_match=skipped_tag)
            deadline = deadline_in(EVENT_WITHIN_SECONDS)
            uid, tag = written(answer, 'home')
            assert uid == t1, answer.text
            _ = await next_upserted(
                streams,
                'step 6: the reopened T1',
                deadline,
                uid=t1,
                etag=tag,
                status='NEEDS-ACTION',
                due='2035-01-02',
            )
            event = await on_both_by(streams, 'step 6: task.removed', deadline)
            assert event == task_removed('home', t2.uid, 'deleted'), event
            _ = await call(b, 'POST', f'/api/lists/home/tasks/{t1}/unskip', 409, if_match=tag)

            # 7. What the server holds.
            held = {key: status_of(properties) for key, properties in held_tasks(setup.dav, setup.lists).items()}
            assert held == {('home', soap): 'NEEDS-ACTION', ('home', t1): 'NEEDS-ACTION'}, held


class _Finished(BaseModel):
    """What the steps read of a finished task."""

    uid: str
    status: str
    finished_at: str


def _query_time(moment: datetime) -> str:
    """`moment` in a query string, where the `+` of an offset would be read as a space."""
    return moment.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')


async def _finished(client: httpx2.AsyncClient, query: str) -> dict[str, str]:
    """The status of each finished task `query` gives, by UID, once they are seen to be newest first."""
    answer = await call(client, 'GET', f'/api/tasks/finished?{query}', 200)
    body = parse_json(answer.text)
    assert isinstance(body, list), body
    tasks = [parse_as(_Finished, task) for task in JSON_ARRAY.validate_python(body)]
    times = [instant(task.finished_at) for task in tasks]
    assert times == sorted(times, reverse=True), tasks
    found = {task.uid: task.status for task in tasks}
    assert len(found) == len(tasks), f'a task is given twice: {tasks}'
    return found


async def _chore_turns_and_history(setup: _Setup):
    began = datetime.now(UTC)
    with setup.calcify():
        async with _household(setup) as house:
            a, b, a_id, b_id, streams = house.a, house.b, house.a_id, house.b_id, house.streams

            # 1. A rotation.
            bins = await new_template(
                a,
                streams,
                'step 1: Bins out',
                {
                    'summary': 'Bins out',
                    'list_id': 'home',
                    'schedule': TUESDAYS,
                    'assignee': {'kind': 'rotation', 'members': [a_id, b_id]},
                    'on_completed': [{'kind': 'create'}],
                },
            )
            t1, _ = await make_instance(a, streams, 'step 1', bins.id, {}, assignee=a_id)
            deadline = await complete_task(a, streams, 'step 1', t1.uid)
            t2, _ = await next_upserted(
                streams,
                'step 1: T2',
                deadline,
                list_id='home',
                template_id=bins.id,
                prev_uid=t1.uid,
                assignee=b_id,
            )

            # 2. Stop the chore.
            _ = await call(a, 'DELETE', f'/api/lists/home/tasks/{t2.uid}', 204, if_match=t2.etag)
            event = await on_both(streams, 'step 2: task.removed')
            assert event == task_removed('home', t2.uid, 'deleted'), event

            # 3. Do one now.
            o1, _ = await make_instance(b, streams, 'step 3', bins.id, {'one_time': True}, one_time=True, assignee=b_id)
            properties = todo_properties(task_lines(setup.dav, setup.lists, 'home', o1.uid))
            assert properties.get('X-CALCIFY-ONE-TIME') == 'yes', properties

            # 4. It runs no actions.
            _ = await complete_task(a, streams, 'step 4: O1', o1.uid)
            soap, _ = await _one_off(a, streams, 'step 4', summary='Buy soap')
            _ = await complete_task(a, streams, 'step 4: the one-off task', soap)

            # 5. It did not use up B's turn.
            t3, _ = await make_instance(a, streams, 'step 5', bins.id, {}, one_time=False, assignee=b_id)
            _, t4 = await _skip(a, streams, 'step 5', t3.uid, template_id=bins.id, assignee=a_id)

            # 6. Finished tasks.
            since = f'since={_query_time(began)}'
            of_the_chore = {t1.uid: 'COMPLETED', o1.uid: 'COMPLETED', t3.uid: 'CANCELLED'}
            found = await _finished(a, since)
            assert found == {**of_the_chore, soap: 'COMPLETED'}, found
            found = await _finished(a, f'{since}&template={bins.id}')
            assert found == of_the_chore, found
            found = await _finished(a, f'since={_query_time(datetime.now(UTC) + timedelta(hours=1))}')
            assert found == {}, found
            _ = await call(a, 'GET', '/api/tasks/finished', 422)

            # 7. What the server holds.
            expected = {('home', uid): status for uid, status in {**of_the_chore, soap: 'COMPLETED'}.items()}
            expected[('home', t4.uid)] = 'NEEDS-ACTION'
            held = {key: status_of(properties) for key, properties in held_tasks(setup.dav, setup.lists).items()}
            assert held == expected, held


async def _deadlines_and_schedules(setup: _Setup):
    with setup.calcify():
        async with _household(setup) as house:
            a, b, streams = house.a, house.b, house.streams

            # 1. Rent: on the 10th, due a week after.
            rent = await new_template(
                a,
                streams,
                'step 1: Rent',
                {
                    'summary': 'Rent',
                    'list_id': 'home',
                    'schedule': {'kind': 'calendar', 'pattern': 'FREQ=MONTHLY;BYMONTHDAY=10', 'starts': '2035-01-01'},
                    'due_rule': {'kind': 'window', 'length': 'P7D'},
                    'on_completed': [{'kind': 'create'}],
                },
            )
            first, event = await start_instance(a, streams, 'step 1', rent.id)
            assert_upserted(event, due='2035-01-17')
            deadline = await complete_task(a, streams, 'step 1', first)
            _ = await next_upserted(
                streams, 'step 1: the next Rent', deadline, template_id=rent.id, prev_uid=first, due='2035-02-17'
            )

            # 2. Short months.
            meters = await new_template(
                a,
                streams,
                'step 2: Read the meters',
                {
                    'summary': 'Read the meters',
                    'list_id': 'home',
                    'schedule': {'kind': 'calendar', 'pattern': 'FREQ=MONTHLY;BYMONTHDAY=31', 'starts': '2035-01-01'},
                    'due_rule': {'kind': 'same_day'},
                    'on_completed': [{'kind': 'create'}],
                },
            )
            uid, event = await start_instance(a, streams, 'step 2', meters.id)
            assert_upserted(event, due='2035-01-31')
            for due in ('2035-02-28', '2035-03-31'):
                deadline = await complete_task(a, streams, 'step 2', uid)
                following, _ = await next_upserted(
                    streams, f'step 2: due {due}', deadline, template_id=meters.id, prev_uid=uid, due=due
                )
                uid = following.uid

            # 3. No deadline.
            water = await new_template(
                a,
                streams,
                'step 3: Water plants',
                {
                    'summary': 'Water plants',
                    'list_id': 'home',
                    'schedule': {'kind': 'after_completion', 'interval': 'P4D'},
                    'due_rule': {'kind': 'no_deadline'},
                    'on_completed': [{'kind': 'create'}],
                },
            )
            plant, event = await start_instance(a, streams, 'step 3', water.id)
            assert_upserted(event, due=None)
            properties = todo_properties(task_lines(setup.dav, setup.lists, 'home', plant))
            assert 'DUE' not in properties, properties

            # 4. Postpone a time to a day.
            filters, _ = await _one_off(a, streams, 'step 4', summary='Change filters', due='2035-01-10T09:00:00-08:00')
            postpone: dict[str, object] = {'due': '2035-01-15'}
            answer = await call(b, 'POST', f'/api/lists/home/tasks/{filters}/postpone', 200, postpone)
            deadline = deadline_in(EVENT_WITHIN_SECONDS)
            _, tag = written(answer, 'home')
            _, event = await next_upserted(streams, 'step 4: the postponed task', deadline, uid=filters, etag=tag)
            assert instant(event.data.get('due')) == datetime(2035, 1, 15, 9, tzinfo=TIMEZONE), event


async def _editing_a_live_chore(setup: _Setup):
    with setup.calcify():
        async with _household(setup) as house:
            a, a_id, b_id, streams = house.a, house.a_id, house.b_id, house.streams

            # 1. A chore for A.
            rent = await new_template(
                a,
                streams,
                'step 1: Rent',
                {
                    'summary': 'Rent',
                    'list_id': 'home',
                    'schedule': {'kind': 'calendar', 'pattern': 'FREQ=MONTHLY;BYMONTHDAY=10', 'starts': '2035-01-01'},
                    'due_rule': {'kind': 'same_day'},
                    'assignee': {'kind': 'fixed', 'member': a_id},
                    'on_completed': [{'kind': 'create'}],
                },
            )
            t1, _ = await make_instance(a, streams, 'step 1', rent.id, {}, due='2035-01-10', assignee=a_id)
            url = f'/api/templates/{rent.id}'

            # 2. An edit that leaves the open task alone.
            rename: dict[str, object] = {'summary': 'Pay the rent', 'change_open_instances': False}
            _ = await save_template(a, streams, 'step 2: the renamed chore', 'PATCH', url, 200, rename)
            soap, _ = await _one_off(a, streams, 'step 2', summary='Buy soap')
            properties = todo_properties(task_lines(setup.dav, setup.lists, 'home', t1.uid))
            assert properties.get('SUMMARY') == 'Rent', properties

            # 3. An edit that reaches it.
            changes: dict[str, object] = {
                'due_rule': {'kind': 'window', 'length': 'P7D'},
                'assignee': {'kind': 'fixed', 'member': b_id},
                'change_open_instances': True,
            }
            answer = await call(a, 'PATCH', url, 200, changes)
            deadline = deadline_in(EVENT_WITHIN_SECONDS)
            # No order is promised between template events and task events.
            a_events, b_events = streams
            on_a = [await next_event_by(a_events, 'step 3: Rent on A', deadline) for _ in range(2)]
            on_b = [await next_event_by(b_events, 'step 3: Rent on B', deadline) for _ in range(2)]
            task_event, template_event = sorted(on_a, key=lambda event: event.name)
            assert sorted(on_b, key=lambda event: event.name) == [task_event, template_event], (on_a, on_b)
            assert template_event == Event('template.upserted', parse_json(answer.text)), template_event
            assert_upserted(task_event, uid=t1.uid, due='2035-01-17', assignee=b_id, summary='Rent')

            # 4. Each edit has to say.
            _ = await call(a, 'PATCH', url, 422, {'summary': 'Rent'})

            # 5. Preview.
            preview: dict[str, object] = {
                'schedule': {
                    'kind': 'calendar',
                    'pattern': 'FREQ=MONTHLY;BYMONTHDAY=31',
                    'starts': '2035-01-01',
                    'weekend': 'before',
                },
                'due_rule': {'kind': 'window', 'length': 'P7D'},
                'day': '2035-01-01',
            }
            answer = await call(a, 'POST', '/api/schedules/preview', 200, preview)
            dates = parse_json(answer.text)
            assert dates == [
                {'schedule_date': '2035-01-31', 'due': '2035-02-07'},
                {'schedule_date': '2035-02-28', 'due': '2035-03-07'},
                {'schedule_date': '2035-03-30', 'due': '2035-04-06'},
                {'schedule_date': '2035-04-30', 'due': '2035-05-07'},
                {'schedule_date': '2035-05-31', 'due': '2035-06-07'},
            ], dates

            # 6. What the server holds.
            held = {key: status_of(properties) for key, properties in held_tasks(setup.dav, setup.lists).items()}
            assert held == {('home', t1.uid): 'NEEDS-ACTION', ('home', soap): 'NEEDS-ACTION'}, held


@pytest.mark.xfail(strict=True, raises=AssertionError, reason='calcify does not serve the front end yet')
def test_hosting(setup: _Setup):
    asyncio.run(_hosting(setup))


@pytest.mark.xfail(strict=True, raises=AssertionError, reason='calcify has no task states yet')
def test_task_states(setup: _Setup):
    asyncio.run(_task_states(setup))


@pytest.mark.xfail(strict=True, raises=AssertionError, reason='chores do not own their turns and history yet')
def test_chore_turns_and_history(setup: _Setup):
    asyncio.run(_chore_turns_and_history(setup))


@pytest.mark.xfail(strict=True, raises=AssertionError, reason='templates have no due rule yet')
def test_deadlines_and_schedules(setup: _Setup):
    asyncio.run(_deadlines_and_schedules(setup))


@pytest.mark.xfail(strict=True, raises=AssertionError, reason='a template edit can not yet say what it reaches')
def test_editing_a_live_chore(setup: _Setup):
    asyncio.run(_editing_a_live_chore(setup))
