"""Phase 3: chores. The set-up, the timing rules and the steps are section 2 of docs/plans/phase-3/README.md."""

import asyncio
from collections.abc import Callable, Collection
from contextlib import AbstractContextManager
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import httpx2
import pytest
from pydantic import BaseModel, ValidationError

from phase_tests.calcify_client import (
    EVENT_WITHIN_SECONDS,
    Event,
    EventTask,
    Streams,
    assert_upserted,
    call,
    deadline_in,
    instant,
    next_event,
    next_event_by,
    object_url,
    on_both,
    on_both_by,
    open_events,
    parse_json,
    parse_snapshot,
    read_events,
    sign_in_member,
    task_removed,
    written,
)
from phase_tests.calcify_server import calcify_command, running_calcify, write_config
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import (
    complete_object,
    dav_client,
    delete_object,
    etag,
    lines_by_uid,
    make_calendar,
    object_lines,
    put_object,
    rewrite_todo,
    todo_properties,
    vtodo,
)
from tests.support.identity_provider import DANA, SAM, IdentityProvider
from tests.support.process import free_port

POLL_INTERVAL_SECONDS = 15
POLLED_WITHIN_SECONDS = 20  # after a direct write: one poll and the time to sync
TIMEZONE = ZoneInfo('America/Los_Angeles')  # as `write_config` sets it

type Lists = dict[str, str]
"""The URL of each task list, by its id."""

type Held = dict[tuple[str, str], dict[str, str]]
"""The properties of tasks on the server, by list id and UID."""


class _Action(BaseModel):
    """What the steps read of a template's action."""

    template_id: str
    changes: dict[str, object] | None = None


class _Template(BaseModel):
    """What the steps read of a template."""

    id: str
    on_completed: list[_Action]


def _parse[T: BaseModel](model: type[T], data: object) -> T:
    try:
        return model.model_validate(data)
    except ValidationError as error:
        raise AssertionError(f'calcify sent {data}, which has not the fields of {model.__name__}') from error


def _url(dav: httpx2.Client, lists: Lists, list_id: str, uid: str) -> str:
    return object_url(dav, lists[list_id], uid)


def _lines(dav: httpx2.Client, lists: Lists, list_id: str, uid: str) -> list[str]:
    return object_lines(dav, _url(dav, lists, list_id, uid))


def _held(dav: httpx2.Client, lists: Lists) -> Held:
    """Every task in the lists."""
    return {
        (list_id, uid): todo_properties(lines)
        for list_id, calendar in lists.items()
        for uid, lines in lines_by_uid(dav, calendar).items()
    }


def _status(properties: dict[str, str]) -> str:
    return properties.get('STATUS', 'NEEDS-ACTION')


def _follow_ups(dav: httpx2.Client, lists: Lists, prev_uid: str, known: Collection[str] = ()) -> Held:
    """The tasks that name `prev_uid` as their predecessor, but for those `known`."""
    return {
        (list_id, uid): properties
        for (list_id, uid), properties in _held(dav, lists).items()
        if properties.get('X-CALCIFY-PREV') == prev_uid and uid not in known
    }


def _chores(tasks: Held) -> list[tuple[str, str]]:
    """The list and the template of each task, in order."""
    return sorted((list_id, properties.get('X-CALCIFY-TEMPLATE', '')) for (list_id, _), properties in tasks.items())


async def _read_until[T](read: Callable[[], T], done: Callable[[T], bool], wait: str, deadline: float) -> T:
    """What `read` gives once it is `done`, which it must be by `deadline` on the loop's clock."""
    while not done(found := read()):
        assert asyncio.get_running_loop().time() < deadline, f'{wait}: not in time, the server holds {found}'
        await asyncio.sleep(0.1)
    return found


def _completed_at(dav: httpx2.Client, lists: Lists, list_id: str, uid: str) -> datetime:
    value = todo_properties(_lines(dav, lists, list_id, uid)).get('COMPLETED', '')
    try:
        return datetime.strptime(value, '%Y%m%dT%H%M%SZ').replace(tzinfo=UTC)
    except ValueError as error:
        raise AssertionError(f'task {uid} has no completion time: {value!r}') from error


def _days_after(completed: datetime, days: int) -> str:
    """The due date `days` after the household's day of `completed`, as calcify sends it."""
    return (completed.astimezone(TIMEZONE).date() + timedelta(days=days)).isoformat()


async def _save_template(
    client: httpx2.AsyncClient,
    streams: Streams,
    wait: str,
    method: str,
    url: str,
    status: int,
    body: dict[str, object],
) -> tuple[_Template, dict[str, object]]:
    """Create or change a template, and give it as read and as sent. Both streams must get it as sent."""
    answer = await call(client, method, url, status, body)
    sent = parse_json(answer.text)
    event = await on_both(streams, f'{wait}: template.upserted')
    assert event == Event('template.upserted', sent), event
    return _parse(_Template, sent), sent


async def _new_template(client: httpx2.AsyncClient, streams: Streams, wait: str, body: dict[str, object]) -> _Template:
    template, _ = await _save_template(client, streams, wait, 'POST', '/templates', 201, body)
    return template


async def _start(
    client: httpx2.AsyncClient,
    streams: Streams,
    wait: str,
    template_id: str,
    assignee: str | None = None,
) -> tuple[str, Event]:
    """Start a template whose list is `home`, and give the new instance's UID and its event."""
    body: dict[str, object] = {} if assignee is None else {'assignee': assignee}
    answer = await call(client, 'POST', f'/templates/{template_id}/instances', 201, body)
    uid, tag = written(answer, 'home')
    event = await on_both(streams, f'{wait}: task.upserted for the started instance')
    assert_upserted(event, uid=uid, etag=tag, list_id='home', template_id=template_id, assignee=assignee, prev_uid=None)
    return uid, event


async def _complete(client: httpx2.AsyncClient, streams: Streams, wait: str, uid: str) -> float:
    """Complete a task in `home` through the API, and give the time by which what follows must arrive."""
    answer = await call(client, 'POST', f'/lists/home/tasks/{uid}/complete', 200)
    deadline = deadline_in(EVENT_WITHIN_SECONDS)
    _ = written(answer, 'home')
    event = await on_both_by(streams, f'{wait}: task.removed', deadline)
    assert event == task_removed('home', uid, 'completed'), event
    return deadline


async def _upserted(streams: Streams, wait: str, deadline: float, **fields: object) -> tuple[EventTask, Event]:
    """The next event of both streams, which must be a `task.upserted` with these fields."""
    event = await on_both_by(streams, wait, deadline)
    assert_upserted(event, **fields)
    return _parse(EventTask, event.data), event


async def _phase_3(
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
            # 1. Sign in.
            a_id, _ = await sign_in_member(a, identity_provider, DANA)
            b_id, _ = await sign_in_member(b, identity_provider, SAM)
            async with open_events(a) as a_response, open_events(b) as b_response:
                a_events, b_events = read_events(a_response), read_events(b_response)
                for events in (a_events, b_events):
                    snapshot = parse_snapshot(await next_event(events))
                    assert snapshot.templates == [], snapshot
                streams = (a_events, b_events)

                # 2. Templates.
                empty = await _new_template(
                    a,
                    streams,
                    'step 2: Empty dishwasher',
                    {'summary': 'Empty dishwasher', 'list_id': 'home', 'alarm': {'before_due': 'PT0S'}},
                )
                create_empty: dict[str, object] = {
                    'kind': 'create',
                    'template_id': empty.id,
                    'due': {'kind': 'offset', 'offset': 'PT4H'},
                    'list_id': 'kitchen',
                    'assignee': {'kind': 'fixed', 'member': a_id},
                }
                start = await _new_template(
                    a,
                    streams,
                    'step 2: Start dishwasher',
                    {
                        'summary': 'Start dishwasher',
                        'list_id': 'home',
                        'on_completed': [{'kind': 'create'}, create_empty],
                    },
                )
                assert [action.template_id for action in start.on_completed] == [start.id, empty.id], start
                _ = await call(a, 'POST', '/templates', 422, {'summary': ' ', 'list_id': 'home'})
                nothing: dict[str, object] = {'kind': 'create', 'template_id': 'no-such-template'}
                refused: dict[str, object] = {'summary': 'Refused', 'list_id': 'home', 'on_completed': [nothing]}
                _ = await call(a, 'POST', '/templates', 422, refused)

                # 3. Start it.
                s1, event = await _start(b, streams, 'step 3', start.id)
                assert_upserted(event, due=None)

                # 4. Complete it elsewhere.
                s1_url = _url(dav, lists, 'home', s1)
                complete_object(dav, s1_url)
                deadline = deadline_in(POLLED_WITHIN_SECONDS)
                event = await on_both_by(streams, 'step 4: task.removed', deadline)
                assert event == task_removed('home', s1, 'completed'), event
                completed = _completed_at(dav, lists, 'home', s1)
                s2, _ = await _upserted(
                    streams,
                    'step 4: the next Start',
                    deadline,
                    list_id='home',
                    template_id=start.id,
                    prev_uid=s1,
                    due=None,
                    assignee=None,
                )
                e1, event = await _upserted(
                    streams,
                    'step 4: Empty',
                    deadline,
                    list_id='kitchen',
                    template_id=empty.id,
                    prev_uid=s1,
                    assignee=a_id,
                    alarm={'before_due': 'PT0S'},
                )
                assert instant(event.data.get('due')) == completed + timedelta(hours=4), event
                for list_id, uid in (('home', s2.uid), ('kitchen', e1.uid)):
                    lines = _lines(dav, lists, list_id, uid)
                    assert f'X-CALCIFY-PREV:{s1}' in lines, lines
                lines = _lines(dav, lists, 'kitchen', e1.uid)
                assert 'BEGIN:VALARM' in lines, lines

                # 5. Repeated poll.
                rewrite_todo(dav, s1_url, {'DESCRIPTION': 'Ran on eco'})
                put_object(dav, urljoin(lists['home'], 'soap.ics'), vtodo('soap', 'SUMMARY:Buy soap'))
                deadline = deadline_in(POLLED_WITHIN_SECONDS)
                _ = await _upserted(streams, 'step 5: the one-off task', deadline, uid='soap', template_id=None)
                open_instances = {
                    key: properties
                    for key, properties in _held(dav, lists).items()
                    if 'X-CALCIFY-TEMPLATE' in properties and _status(properties) == 'NEEDS-ACTION'
                }
                assert _chores(open_instances) == [('home', start.id), ('kitchen', empty.id)], open_instances

                # 6. Un-complete.
                notes: dict[str, object] = {'description': 'Top rack first'}
                answer = await call(b, 'PATCH', f'/lists/kitchen/tasks/{e1.uid}', 200, notes, e1.etag)
                _, edited_tag = written(answer, 'kitchen')
                _ = await _upserted(
                    streams,
                    'step 6: the edit of Empty',
                    deadline_in(EVENT_WITHIN_SECONDS),
                    uid=e1.uid,
                    etag=edited_tag,
                    description='Top rack first',
                )
                rewrite_todo(dav, s1_url, {'STATUS': 'NEEDS-ACTION', 'COMPLETED': None})
                deadline = deadline_in(POLLED_WITHIN_SECONDS)
                _ = await _upserted(streams, 'step 6: the reopened Start', deadline, uid=s1, status='NEEDS-ACTION')
                event = await on_both_by(streams, 'step 6: task.removed', deadline)
                assert event == task_removed('home', s2.uid, 'deleted'), event
                assert ('kitchen', e1.uid) in _held(dav, lists), 'step 6: E1 is gone from the server'

                # 7. Rotation.
                water = await _new_template(
                    a,
                    streams,
                    'step 7: Water plants',
                    {
                        'summary': 'Water plants',
                        'list_id': 'home',
                        'schedule': {'kind': 'after_completion', 'interval': 'P4D'},
                        'on_completed': [{'kind': 'create', 'assignee': {'kind': 'rotation', 'members': [a_id, b_id]}}],
                    },
                )
                plant, _ = await _start(a, streams, 'step 7', water.id, assignee=a_id)
                watered: list[str] = []
                for assignee in (b_id, a_id, b_id):
                    deadline = await _complete(a, streams, 'step 7', plant)
                    watered.append(plant)
                    following, _ = await _upserted(
                        streams,
                        'step 7: the next instance',
                        deadline,
                        list_id='home',
                        template_id=water.id,
                        prev_uid=plant,
                        assignee=assignee,
                        due=_days_after(_completed_at(dav, lists, 'home', plant), 4),
                    )
                    plant = following.uid

                # 8. Calendar.
                bins = await _new_template(
                    a,
                    streams,
                    'step 8: Bins out',
                    {
                        'summary': 'Bins out',
                        'list_id': 'home',
                        'schedule': {'kind': 'calendar', 'pattern': 'FREQ=WEEKLY;BYDAY=TU', 'starts': '2035-01-02'},
                        'on_completed': [{'kind': 'create'}],
                        'settings': {'apply_edits_to_open_instances': False},
                    },
                )
                bins1, event = await _start(a, streams, 'step 8', bins.id)
                assert_upserted(event, due='2035-01-02')
                deadline = await _complete(a, streams, 'step 8', bins1)
                bins2, _ = await _upserted(
                    streams,
                    'step 8: the next instance',
                    deadline,
                    template_id=bins.id,
                    prev_uid=bins1,
                    due='2035-01-09',
                )

                # 9. Update.
                dana_is_home = await _new_template(
                    a,
                    streams,
                    'step 9: Dana is home',
                    {
                        'summary': 'Dana is home',
                        'list_id': 'home',
                        'on_completed': [{'kind': 'update', 'template_id': water.id, 'changes': {'assignee': a_id}}],
                    },
                )
                assert [action.changes for action in dana_is_home.on_completed] == [{'assignee': a_id}], dana_is_home
                arrival, _ = await _start(a, streams, 'step 9', dana_is_home.id)
                deadline = await _complete(a, streams, 'step 9', arrival)
                _ = await _upserted(streams, 'step 9: the reassigned Water plants', deadline, uid=plant, assignee=a_id)

                # 10. Template edits.
                rename: dict[str, object] = {'summary': 'Put the bins out'}
                _, renamed_bins = await _save_template(
                    a, streams, 'step 10: Bins out', 'PATCH', f'/templates/{bins.id}', 200, rename
                )
                changes: dict[str, object] = {
                    'summary': 'Water the plants',
                    'schedule': {'kind': 'after_completion', 'interval': 'P7D'},
                }
                answer = await call(a, 'PATCH', f'/templates/{water.id}', 200, changes)
                deadline = deadline_in(EVENT_WITHIN_SECONDS)
                # No order is promised between template events and task events.
                on_a = [await next_event_by(a_events, 'step 10: Water plants on A', deadline) for _ in range(2)]
                on_b = [await next_event_by(b_events, 'step 10: Water plants on B', deadline) for _ in range(2)]
                task_event, template_event = sorted(on_a, key=lambda event: event.name)
                assert sorted(on_b, key=lambda event: event.name) == [task_event, template_event], (on_a, on_b)
                assert template_event == Event('template.upserted', parse_json(answer.text)), template_event
                assert_upserted(
                    task_event,
                    uid=plant,
                    summary='Water the plants',
                    due=_days_after(_completed_at(dav, lists, 'home', watered[-1]), 7),
                )
                lines = _lines(dav, lists, 'home', bins2.uid)
                assert 'SUMMARY:Bins out' in lines, lines

                # 11. Delete a template.
                _ = await call(a, 'DELETE', f'/templates/{bins.id}', 204)
                event = await on_both(streams, 'step 11: template.removed')
                assert event == Event('template.removed', renamed_bins), event
                _ = await _complete(a, streams, 'step 11', bins2.uid)

                # 12. Stop a chore.
                delete_object(dav, _url(dav, lists, 'home', plant))
                event = await on_both(streams, 'step 12: task.removed', POLLED_WITHIN_SECONDS)
                assert event == task_removed('home', plant, 'deleted'), event
                put_object(dav, urljoin(lists['home'], 'bags.ics'), vtodo('bags', 'SUMMARY:Buy bin bags'))
                deadline = deadline_in(POLLED_WITHIN_SECONDS)
                _ = await _upserted(streams, 'step 12: the one-off task', deadline, uid='bags')

                # 13. Restart mid-trigger. calcify stops as soon as the server holds a follow-up.
                complete_object(dav, s1_url)
                _ = await _read_until(
                    partial(_follow_ups, dav, lists, s1, {e1.uid}),
                    bool,
                    'step 13: a first follow-up',
                    deadline_in(POLLED_WITHIN_SECONDS),
                )

        dishwasher = [('home', start.id), ('kitchen', empty.id)]
        with calcify():
            follow_ups = await _read_until(
                partial(_follow_ups, dav, lists, s1, {e1.uid}),
                lambda found: set(_chores(found)) >= set(dishwasher),
                'step 13: both follow-ups',
                deadline_in(POLLED_WITHIN_SECONDS),
            )
            assert _chores(follow_ups) == dishwasher, follow_ups
            assert ('kitchen', e1.uid) in _held(dav, lists), 'step 13: E1 is gone from the server'
            async with open_events(a) as response:
                snapshot = parse_snapshot(await next_event(read_events(response)))
            remaining = sorted(template.id for template in snapshot.templates)
            assert remaining == sorted([start.id, empty.id, water.id, dana_is_home.id]), snapshot
            uids = dict(follow_ups.keys())
            s3, e3 = uids['home'], uids['kitchen']

        # 14. Completed while stopped.
        complete_object(dav, _url(dav, lists, 'home', s3))
        with calcify():
            follow_ups = await _read_until(
                partial(_follow_ups, dav, lists, s3),
                lambda found: set(_chores(found)) >= set(dishwasher),
                'step 14: both follow-ups',
                deadline_in(POLLED_WITHIN_SECONDS),
            )
            assert _chores(follow_ups) == dishwasher, follow_ups

            # 15. Reopen through the API.
            s3_tag = etag(dav, _url(dav, lists, 'home', s3))
            answer = await call(a, 'POST', f'/lists/home/tasks/{s3}/reopen', 200, if_match=s3_tag)
            deadline = deadline_in(EVENT_WITHIN_SECONDS)
            _ = written(answer, 'home')
            _ = await _read_until(
                partial(_follow_ups, dav, lists, s3),
                lambda found: not found,
                'step 15: the follow-ups are gone',
                deadline,
            )

            # 16. What the server holds.
            completed_uids = [s1, *watered, bins1, bins2.uid, arrival]
            expected = {
                **{('home', uid): 'COMPLETED' for uid in completed_uids},
                **{('home', uid): 'NEEDS-ACTION' for uid in (s3, 'soap', 'bags')},
                **{('kitchen', uid): 'NEEDS-ACTION' for uid in (e1.uid, e3)},
            }
            held = {key: _status(properties) for key, properties in _held(dav, lists).items()}
            assert held == expected, held


@pytest.mark.xfail(strict=True, raises=AssertionError, reason='phase 3 is not built yet')
def test_phase_3(caldav_server: CalDavAccount, identity_provider: IdentityProvider, tmp_path: Path):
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
        asyncio.run(_phase_3(dav, public_url, identity_provider, lists, calcify))
