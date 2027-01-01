"""Phase 2: a shared to-do list. The steps and the seeded data are section 2 of docs/plans/phase-2/README.md."""

import asyncio
import json
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx2
import pytest
from pydantic import ValidationError

from phase_tests.calcify_client import (
    EVENT_WITHIN_SECONDS,
    JSON_ARRAY,
    Event,
    EventTask,
    assert_upserted,
    call,
    deadline_in,
    instant,
    next_event,
    next_event_by,
    object_url,
    on_both,
    open_events,
    parse_json,
    parse_snapshot,
    read_events,
    sign_in_member,
    task_removed,
    written,
)
from phase_tests.calcify_server import calcify_command, running_calcify
from tests.support.calcify_config import write_config
from tests.support.caldav import CalDavAccount, CalDavServerError
from tests.support.caldav_client import (
    calendars,
    dav_client,
    etag,
    make_calendar,
    object_lines,
    objects_by_uid,
    put_object,
    vtodo,
)
from tests.support.identity_provider import DANA, SAM, IdentityProvider
from tests.support.process import free_port

POLL_INTERVAL_SECONDS = 30
POLLED_WITHIN_SECONDS = 35  # one poll and the time to sync
SEEDED_UID = 'water-plants'
UNMODELED = ['X-APPLE-SORT-ORDER:734000000', 'LOCATION:The hall cupboard']


def _check_seeded(lines: list[str]):
    """The CalDAV server must have kept what step 4 checks calcify keeps."""
    missing = [line for line in UNMODELED if line not in lines]
    if missing:
        raise CalDavServerError(f'the server dropped {missing} from the seeded object:\n' + '\n'.join(lines))


def _member(member_id: str, name: str) -> dict[str, object]:
    return {'id': member_id, 'name': name}


def _in_order(members: list[object]) -> list[object]:
    return sorted(members, key=lambda member: json.dumps(member, sort_keys=True))


def _snapshot(event: Event) -> tuple[list[object], list[object], dict[str, EventTask]]:
    """The members in order, the lists, and the tasks by UID."""
    snapshot = parse_snapshot(event)
    return _in_order(snapshot.members), snapshot.lists, {task.uid: task for task in snapshot.tasks}


async def _phase_2(
    dav: httpx2.Client, public_url: str, identity_provider: IdentityProvider, home: str, seeded_url: str
):
    async with (
        httpx2.AsyncClient(base_url=public_url, trust_env=False, timeout=10) as a,
        httpx2.AsyncClient(base_url=public_url, trust_env=False, timeout=10) as b,
    ):
        # 1. Both sign in. A hears of B.
        a_id, a_name = await sign_in_member(a, identity_provider, DANA)
        assert a_id == 'dana', a_id
        async with open_events(a) as a_response:
            a_events = read_events(a_response)
            first = await next_event(a_events)
            assert first.name == 'snapshot', first

            b_id, b_name = await sign_in_member(b, identity_provider, SAM)
            assert b_id != a_id, b_id
            joined = await next_event_by(a_events, 'step 1: member.upserted on A', deadline_in(EVENT_WITHIN_SECONDS))
            assert joined == Event('member.upserted', _member(b_id, b_name)), joined

            # 2. B's snapshot.
            async with open_events(b) as b_response:
                b_events = read_events(b_response)
                members, lists, tasks = _snapshot(await next_event(b_events))
                assert members == _in_order([_member(a_id, a_name), _member(b_id, b_name)]), members
                assert lists == [{'id': 'home', 'name': 'Home'}], lists
                assert list(tasks) == [SEEDED_UID], tasks
                seeded_tag = tasks[SEEDED_UID].etag
                assert seeded_tag == etag(dav, seeded_url), tasks
                streams = (a_events, b_events)

                # 3. Create.
                due = '2027-01-05T17:00:00-08:00'
                new: dict[str, object] = {'summary': 'Buy milk', 'due': due, 'assignee': b_id}
                answer = await call(a, 'POST', '/api/lists/home/tasks', 201, new)
                milk_uid, milk_tag = written(answer, 'home')
                event = await on_both(streams, 'step 3: task.upserted')
                assert_upserted(event, uid=milk_uid, etag=milk_tag, summary='Buy milk', assignee=b_id)
                assert instant(event.data.get('due')) == datetime.fromisoformat(due), event
                milk_url = object_url(dav, home, milk_uid)
                assert etag(dav, milk_url) == milk_tag

                # 4. Edit, keeping what calcify does not model.
                edit: dict[str, object] = {'summary': 'Water all the plants'}
                answer = await call(b, 'PATCH', f'/api/lists/home/tasks/{SEEDED_UID}', 200, edit, seeded_tag)
                uid, edited_tag = written(answer, 'home')
                assert uid == SEEDED_UID, answer.text
                assert edited_tag != seeded_tag, answer.text
                event = await on_both(streams, 'step 4: task.upserted')
                assert_upserted(event, uid=SEEDED_UID, etag=edited_tag, summary='Water all the plants')
                lines = object_lines(dav, object_url(dav, home, SEEDED_UID))
                assert {'SUMMARY:Water all the plants', *UNMODELED} <= set(lines), lines

                # 5. Assign and claim.
                answer = await call(a, 'POST', '/api/lists/home/tasks', 201, {'summary': 'Take out the bins'})
                bins_uid, bins_tag = written(answer, 'home')
                event = await on_both(streams, 'step 5: task.upserted for the new task')
                assert_upserted(event, uid=bins_uid, etag=bins_tag, assignee=None)
                bins = f'/api/lists/home/tasks/{bins_uid}'
                answer = await call(b, 'PATCH', bins, 200, {'assignee': b_id}, bins_tag)
                _, claimed_tag = written(answer, 'home')
                _ = await call(a, 'PATCH', bins, 412, {'assignee': a_id}, bins_tag)
                event = await on_both(streams, 'step 5: task.upserted for the claim')
                assert_upserted(event, uid=bins_uid, etag=claimed_tag, assignee=b_id)
                _ = await call(a, 'PATCH', bins, 422, {'assignee': 'nobody'}, claimed_tag)

                # 6. A stale edit after another client's write.
                inside = object_lines(dav, milk_url)[1:-1]  # `put_object` adds the VCALENDAR around them
                kept = [line for line in inside if not line.startswith(('VERSION', 'PRODID'))]
                rewritten = ['SUMMARY:Buy oat milk' if line.startswith('SUMMARY') else line for line in kept]
                put_object(dav, milk_url, rewritten)
                direct_tag = etag(dav, milk_url)
                direct_lines = object_lines(dav, milk_url)
                _ = await call(a, 'PATCH', f'/api/lists/home/tasks/{milk_uid}', 412, {'summary': 'Stale'}, milk_tag)
                event = await on_both(streams, "step 6: task.upserted for the other client's write")
                assert_upserted(event, uid=milk_uid, etag=direct_tag, summary='Buy oat milk')
                assert object_lines(dav, milk_url) == direct_lines

                # 7. Complete. A finished task can't be completed, edited or deleted.
                answer = await call(b, 'POST', f'{bins}/complete', 200)
                _, completed_tag = written(answer, 'home')
                assert completed_tag != claimed_tag, answer.text
                event = await on_both(streams, 'step 7: task.removed')
                assert event == task_removed('home', bins_uid, 'completed'), event
                bins_url = object_url(dav, home, bins_uid)
                completed = object_lines(dav, bins_url)
                assert 'STATUS:COMPLETED' in completed, completed
                assert any(line.startswith('COMPLETED') for line in completed), completed
                _ = await call(b, 'POST', f'{bins}/complete', 409)
                _ = await call(b, 'PATCH', bins, 409, {'summary': 'Too late'}, completed_tag)
                _ = await call(b, 'DELETE', bins, 409, if_match=completed_tag)
                assert object_lines(dav, bins_url) == completed

                # 8. Reopen.
                answer = await call(a, 'POST', f'{bins}/reopen', 200, if_match=completed_tag)
                _, reopened_tag = written(answer, 'home')
                event = await on_both(streams, 'step 8: task.upserted')
                assert_upserted(event, uid=bins_uid, etag=reopened_tag, assignee=b_id)
                reopened = object_lines(dav, bins_url)
                assert 'STATUS:COMPLETED' not in reopened, reopened
                assert not any(line.startswith('COMPLETED') for line in reopened), reopened
                _ = await call(a, 'POST', f'{bins}/reopen', 412, if_match=completed_tag)

                # 9. Delete.
                milk = f'/api/lists/home/tasks/{milk_uid}'
                _ = await call(a, 'DELETE', milk, 412, if_match=milk_tag)
                _ = await call(a, 'DELETE', milk, 204, if_match=direct_tag)
                event = await on_both(streams, 'step 9: task.removed')
                assert event == task_removed('home', milk_uid, 'deleted'), event

                # 10. A list made by another client.
                errands = make_calendar(dav, 'errands', name='Errands')
                event = await on_both(streams, 'step 10: list.upserted', POLLED_WITHIN_SECONDS)
                assert event == Event('list.upserted', {'id': 'errands', 'name': 'Errands'}), event
                answer = await call(a, 'POST', '/api/lists/errands/tasks', 201, {'summary': 'Post the letter'})
                letter_uid, letter_tag = written(answer, 'errands')
                event = await on_both(streams, 'step 10: task.upserted')
                assert_upserted(event, uid=letter_uid, etag=letter_tag, list_id='errands')

                # 11. Members.
                _ = await call(b, 'GET', '/api/members', 403)
                answer = await call(a, 'GET', '/api/members', 200)
                try:
                    found = JSON_ARRAY.validate_json(answer.text)
                except ValidationError as error:
                    raise AssertionError(f'not a list of members: {answer.text}') from error
                assert _in_order(found) == members, found
                renamed = _member(b_id, 'Samantha')
                answer = await call(a, 'PATCH', f'/api/members/{b_id}', 200, {'name': 'Samantha'})
                assert parse_json(answer.text) == renamed, answer.text
                event = await on_both(streams, 'step 11: member.upserted for the rename')
                assert event == Event('member.upserted', renamed), event

                _ = await call(a, 'DELETE', f'/api/members/{b_id}', 204)
                event = await next_event_by(a_events, 'step 11: member.removed on A', deadline_in(EVENT_WITHIN_SECONDS))
                assert event == Event('member.removed', renamed), event
                _ = await call(b, 'GET', '/api/me', 401)
                async with open_events(a) as response:
                    members, _lists, tasks = _snapshot(await next_event(read_events(response)))
                assert members == [_member(a_id, a_name)], members
                assert bins_uid in tasks, tasks
                assert tasks[bins_uid].assignee == b_id, tasks

                assert await sign_in_member(b, identity_provider, SAM) == (b_id, 'Samantha')
                event = await next_event_by(
                    a_events, 'step 11: member.upserted on A', deadline_in(EVENT_WITHIN_SECONDS)
                )
                assert event == Event('member.upserted', renamed), event

        # 12. What the server holds.
        held = {
            path: set(uids)
            for path, calendar in calendars(dav).items()
            if 'VTODO' in calendar.components and (uids := objects_by_uid(dav, urljoin(home, path)))
        }
        expected = {urlsplit(home).path: {SEEDED_UID, bins_uid}, urlsplit(errands).path: {letter_uid}}
        assert held == expected, held
        lines = object_lines(dav, object_url(dav, home, SEEDED_UID))
        assert {'SUMMARY:Water all the plants', *UNMODELED} <= set(lines), lines
        lines = object_lines(dav, object_url(dav, home, bins_uid))
        assert f'X-CALCIFY-ASSIGNEE:{b_id}' in lines, lines
        assert 'STATUS:COMPLETED' not in lines, lines


def test_phase_2(caldav_server: CalDavAccount, identity_provider: IdentityProvider, tmp_path: Path):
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
        # Seeded before calcify starts.
        home = make_calendar(dav, 'home', name='Home')
        seeded_url = urljoin(home, 'seeded.ics')
        put_object(dav, seeded_url, vtodo(SEEDED_UID, 'SUMMARY:Water the plants', *UNMODELED))
        _check_seeded(object_lines(dav, seeded_url))
        with running_calcify(calcify_command(port), f'{public_url}/', config):
            asyncio.run(_phase_2(dav, public_url, identity_provider, home, seeded_url))


@pytest.mark.parametrize('dropped', UNMODELED)
def test_a_server_that_drops_an_unmodeled_property_is_not_blamed_on_calcify(dropped: str):
    lines = vtodo(SEEDED_UID, *(line for line in UNMODELED if line != dropped))

    with pytest.raises(CalDavServerError):
        _check_seeded(lines)
