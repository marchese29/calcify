"""Phase 4: overdue, history and faster change notices. The steps are section 2 of docs/plans/phase-4/README.md."""

import asyncio
from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractContextManager, asynccontextmanager
from functools import partial
from pathlib import Path
from urllib.parse import urljoin

import httpx2
import pytest
from pydantic import BaseModel

from phase_tests.calcify_client import (
    EVENT_WITHIN_SECONDS,
    JSON_ARRAY,
    Event,
    Lists,
    assert_upserted,
    call,
    complete_task,
    deadline_in,
    follow_ups_of,
    held_tasks,
    new_template,
    next_event,
    next_upserted,
    on_both,
    on_both_by,
    open_events,
    parse_as,
    parse_json,
    parse_snapshot,
    read_events,
    sign_in_member,
    start_instance,
    status_of,
    task_lines,
    task_removed,
    task_url,
    written,
)
from phase_tests.calcify_server import calcify_command, running_calcify, write_config
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import (
    complete_object,
    dav_client,
    etag,
    make_calendar,
    put_object,
    rewrite_todo,
    share_calendar,
    todo_properties,
    vtodo,
)
from tests.support.identity_provider import DANA, SAM, IdentityProvider
from tests.support.jmap import jmap_url
from tests.support.process import free_port

POLL_INTERVAL_SECONDS = 15
POLLED_WITHIN_SECONDS = 20  # after a direct write: one poll and the time to sync

SLOW_POLL_INTERVAL_SECONDS = 300  # with push on, as in a household that uses it
# Only bounds a failure: what proves push is the cause `/api/status` gives.
FAILS_AFTER_SECONDS = 60


class _Past(BaseModel):
    """What the steps read of a task in a history."""

    list_id: str
    uid: str
    status: str


async def _history(client: httpx2.AsyncClient, list_id: str, uid: str) -> list[_Past]:
    answer = await call(client, 'GET', f'/api/lists/{list_id}/tasks/{uid}/history', 200)
    body = parse_json(answer.text)
    assert isinstance(body, list), body
    return [parse_as(_Past, task) for task in JSON_ARRAY.validate_python(body)]


async def _phase_4(
    dav: httpx2.Client,
    public_url: str,
    identity_provider: IdentityProvider,
    lists: Lists,
    calcify: Callable[[], AbstractContextManager[None]],
):
    async with (
        httpx2.AsyncClient(base_url=public_url, trust_env=False, timeout=10) as a,
        httpx2.AsyncClient(base_url=public_url, trust_env=False, timeout=10) as b,
    ):
        with calcify():
            a_id, _ = await sign_in_member(a, identity_provider, DANA)
            b_id, _ = await sign_in_member(b, identity_provider, SAM)
            async with open_events(a) as a_response, open_events(b) as b_response:
                streams = (read_events(a_response), read_events(b_response))
                for events in streams:
                    _ = parse_snapshot(await next_event(events))

                # 1. A chore.
                rotation: dict[str, object] = {'kind': 'rotation', 'members': [a_id, b_id]}
                bins = await new_template(
                    a,
                    streams,
                    'step 1: Bins out',
                    {
                        'summary': 'Bins out',
                        'list_id': 'home',
                        'schedule': {'kind': 'calendar', 'pattern': 'FREQ=WEEKLY;BYDAY=TU', 'starts': '2035-01-02'},
                        'on_completed': [{'kind': 'create', 'list_id': 'kitchen', 'assignee': rotation}],
                    },
                )
                t1, event = await start_instance(a, streams, 'step 1', bins.id, assignee=a_id)
                assert_upserted(event, due='2035-01-02')

                # 2. Postpone.
                postpone: dict[str, object] = {'due': '2035-01-10'}
                answer = await call(b, 'POST', f'/api/lists/home/tasks/{t1}/postpone', 200, postpone)
                deadline = deadline_in(EVENT_WITHIN_SECONDS)
                uid, tag = written(answer, 'home')
                assert uid == t1, answer.text
                _ = await next_upserted(
                    streams, 'step 2: the postponed T1', deadline, uid=t1, etag=tag, due='2035-01-10'
                )
                properties = todo_properties(task_lines(dav, lists, 'home', t1))
                assert properties.get('DUE') == '20350110', properties
                shift: dict[str, object] = {'due': '2035-01-17', 'shift_schedule': True}
                _ = await call(b, 'POST', f'/api/lists/home/tasks/{t1}/postpone', 422, shift)

                # 3. The schedule did not move.
                deadline = await complete_task(a, streams, 'step 3', t1)
                t2, _ = await next_upserted(
                    streams,
                    'step 3: T2',
                    deadline,
                    list_id='kitchen',
                    template_id=bins.id,
                    prev_uid=t1,
                    due='2035-01-16',
                    assignee=b_id,
                )

                # 4. Skip.
                answer = await call(a, 'POST', f'/api/lists/kitchen/tasks/{t2.uid}/skip', 200)
                deadline = deadline_in(EVENT_WITHIN_SECONDS)
                uid, tag = written(answer, 'kitchen')
                assert uid == t2.uid and tag != t2.etag, answer.text
                t3, _ = await next_upserted(
                    streams,
                    'step 4: T3',
                    deadline,
                    list_id='kitchen',
                    template_id=bins.id,
                    prev_uid=t2.uid,
                    due='2035-01-23',
                    assignee=a_id,
                )
                event = await on_both_by(streams, 'step 4: task.removed for T2', deadline)
                assert event == task_removed('kitchen', t2.uid, 'skipped'), event
                t2_url = task_url(dav, lists, 'kitchen', t2.uid)
                properties = todo_properties(task_lines(dav, lists, 'kitchen', t2.uid))
                assert status_of(properties) == 'CANCELLED', properties
                assert etag(dav, t2_url) == tag, f'step 4: skip returned {tag}, which is not the ETag of T2'
                _ = await call(a, 'POST', f'/api/lists/kitchen/tasks/{t2.uid}/skip', 409)
                _ = await call(a, 'POST', f'/api/lists/kitchen/tasks/{t2.uid}/postpone', 409, {'due': '2035-02-06'})
                named = follow_ups_of(dav, lists, t2.uid)
                assert list(named) == [('kitchen', t3.uid)], named

                # 5. Skip a one-off.
                answer = await call(a, 'POST', '/api/lists/home/tasks', 201, {'summary': 'Buy soap'})
                deadline = deadline_in(EVENT_WITHIN_SECONDS)
                soap, tag = written(answer, 'home')
                _ = await next_upserted(
                    streams, 'step 5: the one-off task', deadline, uid=soap, etag=tag, template_id=None
                )
                answer = await call(a, 'POST', f'/api/lists/home/tasks/{soap}/skip', 200)
                deadline = deadline_in(EVENT_WITHIN_SECONDS)
                uid, _ = written(answer, 'home')
                assert uid == soap, answer.text
                event = await on_both_by(streams, 'step 5: task.removed', deadline)
                assert event == task_removed('home', soap, 'skipped'), event

                # 6. Complete it elsewhere.
                complete_object(dav, task_url(dav, lists, 'kitchen', t3.uid))
                deadline = deadline_in(POLLED_WITHIN_SECONDS)
                event = await on_both_by(streams, 'step 6: task.removed', deadline)
                assert event == task_removed('kitchen', t3.uid, 'completed'), event
                t4, _ = await next_upserted(
                    streams,
                    'step 6: T4',
                    deadline,
                    list_id='kitchen',
                    template_id=bins.id,
                    prev_uid=t3.uid,
                    due='2035-01-30',
                    assignee=b_id,
                )

                # 7. History.
                history = await _history(a, 'kitchen', t4.uid)
                assert history == [
                    _Past(list_id='kitchen', uid=t3.uid, status='COMPLETED'),
                    _Past(list_id='kitchen', uid=t2.uid, status='CANCELLED'),
                    _Past(list_id='home', uid=t1, status='COMPLETED'),
                ], history
                earlier = await _history(a, 'home', t1)
                assert earlier == [], earlier
                _ = await call(a, 'GET', '/api/lists/home/tasks/no-such-task/history', 404)

        # 8. Restart.
        with calcify():
            async with open_events(a) as response:
                snapshot = parse_snapshot(await next_event(read_events(response)))
            assert [task.uid for task in snapshot.tasks] == [t4.uid], snapshot
            after = await _history(a, 'kitchen', t4.uid)
            assert after == history, after

            # 9. What the server holds.
            expected = {
                ('home', t1): 'COMPLETED',
                ('kitchen', t2.uid): 'CANCELLED',
                ('kitchen', t3.uid): 'COMPLETED',
                ('kitchen', t4.uid): 'NEEDS-ACTION',
                ('home', soap): 'CANCELLED',
            }
            held = {key: status_of(properties) for key, properties in held_tasks(dav, lists).items()}
            assert held == expected, held


class _LastSync(BaseModel):
    cause: str


class _Push(BaseModel):
    connected: bool
    healthy: bool


class _Status(BaseModel):
    """What the steps read of `/api/status`."""

    syncs: int
    last_sync: _LastSync | None
    push: _Push | None


async def _status(client: httpx2.AsyncClient) -> _Status:
    answer = await call(client, 'GET', '/api/status', 200)
    return parse_as(_Status, parse_json(answer.text))


async def _status_when(client: httpx2.AsyncClient, wait: str, reached: Callable[[_Status], bool]) -> _Status:
    """Asks for `/api/status`, again as soon as each answer is in, until one has `reached` what is waited for."""
    status = None
    try:
        async with asyncio.timeout(FAILS_AFTER_SECONDS):
            while True:
                status = await _status(client)
                if reached(status):
                    return status
    except TimeoutError:
        raise AssertionError(f'{wait}: /api/status still gave {status}') from None


@asynccontextmanager
async def _by_announcement(client: httpx2.AsyncClient, step: str) -> AsyncGenerator[None]:
    """Fails unless the last sync pass to have ended, once more have ended than when the block began, was for an
    announcement."""
    before = await _status(client)
    yield
    # An event is sent during its pass, which is counted only once it ends.
    after = await _status_when(client, step, lambda status: status.syncs > before.syncs)
    cause = after.last_sync and after.last_sync.cause
    assert cause == 'announcement', f'{step}: the change came with a sync caused by {cause}'


async def _jmap_push(
    dav: httpx2.Client,
    sharer: httpx2.Client,
    public_url: str,
    identity_provider: IdentityProvider,
    home: str,
    calcify: Callable[[], AbstractContextManager[None]],
):
    """`dav` is calcify's own account, and `sharer` the one it shares `home` with."""
    async with (
        httpx2.AsyncClient(base_url=public_url, trust_env=False, timeout=10) as a,
        httpx2.AsyncClient(base_url=public_url, trust_env=False, timeout=10) as b,
    ):
        with calcify():
            _ = await sign_in_member(a, identity_provider, DANA)
            _ = await sign_in_member(b, identity_provider, SAM)
            async with open_events(a) as a_response, open_events(b) as b_response:
                streams = (read_events(a_response), read_events(b_response))
                for events in streams:
                    _ = parse_snapshot(await next_event(events))
                # The sync for the stream's opening is over, so that it can't be what brings step 1 in.
                status = await _status_when(a, 'before step 1', lambda status: status.syncs > 0)
                assert status.push is not None, 'calcify runs with jmap_url, and /api/status gave no push'

                # 1. A new task by the owner.
                url = urljoin(home, 'bins.ics')
                async with _by_announcement(a, 'step 1'):
                    put_object(dav, url, vtodo('bins', 'SUMMARY:Bins out'))
                    deadline = deadline_in(FAILS_AFTER_SECONDS)
                    _ = await next_upserted(
                        streams, 'step 1: the new task', deadline, list_id='home', uid='bins', summary='Bins out'
                    )

                # 2. An edit by the second account.
                async with _by_announcement(a, 'step 2'):
                    rewrite_todo(sharer, url, {'SUMMARY': 'Recycling out'})
                    deadline = deadline_in(FAILS_AFTER_SECONDS)
                    _ = await next_upserted(
                        streams, 'step 2: the edit', deadline, list_id='home', uid='bins', summary='Recycling out'
                    )

                # 3. A completion by the second account.
                async with _by_announcement(a, 'step 3'):
                    complete_object(sharer, url)
                    event = await on_both(streams, 'step 3: task.removed', FAILS_AFTER_SECONDS)
                    assert event == task_removed('home', 'bins', 'completed'), event

                # 4. A new list by the owner.
                async with _by_announcement(a, 'step 4'):
                    _ = make_calendar(dav, 'errands', name='Errands')
                    event = await on_both(streams, 'step 4: list.upserted', FAILS_AFTER_SECONDS)
                    assert event == Event('list.upserted', {'id': 'errands', 'name': 'Errands'}), event


def test_postpone_skip_and_history(caldav_server: CalDavAccount, identity_provider: IdentityProvider, tmp_path: Path):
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
    )

    with dav_client(caldav_server) as dav:
        lists = {
            'home': make_calendar(dav, 'home', name='Home'),
            'kitchen': make_calendar(dav, 'kitchen', name='Kitchen'),
        }
        calcify = partial(running_calcify, calcify_command(port), f'{public_url}/', config)
        asyncio.run(_phase_4(dav, public_url, identity_provider, lists, calcify))


@pytest.mark.usefixtures('stalwart_only')
def test_jmap_push(
    caldav_server: CalDavAccount,
    new_caldav_account: Callable[[], CalDavAccount],
    identity_provider: IdentityProvider,
    tmp_path: Path,
):
    port = free_port()
    public_url = f'http://127.0.0.1:{port}'
    config = tmp_path / 'calcify.toml'
    write_config(
        config,
        database=tmp_path / 'calcify.db',
        public_url=public_url,
        caldav=caldav_server,
        identity_provider=identity_provider,
        poll_interval_seconds=SLOW_POLL_INTERVAL_SECONDS,
        jmap_url=jmap_url(caldav_server),
    )

    with dav_client(caldav_server) as dav, dav_client(new_caldav_account()) as sharer:
        home = make_calendar(dav, 'home', name='Home')
        share_calendar(dav, home, sharer)
        calcify = partial(running_calcify, calcify_command(port), f'{public_url}/', config)
        asyncio.run(_jmap_push(dav, sharer, public_url, identity_provider, home, calcify))
