"""What chores do, with calcify run as a process."""

import signal
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import httpx2

from calcify.db import Database
from tests.support.account import put_task
from tests.support.api import session_cookie
from tests.support.caldav_client import (
    complete_object,
    lines_by_uid,
    object_lines,
    objects_by_uid,
    rewrite_todo,
    todo_properties,
)
from tests.support.calcify_process import (
    LIMIT_SECONDS,
    Settings,
    calcify_process,
    checkpoint,
    eventually,
    serves,
    sign_in,
    snapshot,
    snapshot_titles,
    snapshot_uids,
    stops,
)
from tests.support.chores import add_chores, follow_ups, followed_up, moment, the_follow_ups


def test_completing_a_chore_creates_its_follow_ups_once(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client
):
    chores = add_chores(settings, dav)
    config = settings.write(tmp_path / 'calcify.toml')

    with calcify_process(port, str(config), tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: checkpoint(settings) is not None)
        complete_object(dav, chores.first)
        eventually(lambda: followed_up(dav, chores))

        _, empty = the_follow_ups(dav, chores)
        assert f'X-CALCIFY-ASSIGNEE:{chores.member}' in empty
        assert 'BEGIN:VALARM' in empty
        completed = moment(object_lines(dav, chores.first), 'COMPLETED')
        assert moment(empty, 'DUE') == completed + timedelta(hours=4)

        held = [set(lines_by_uid(dav, url)) for url in (chores.start_list, chores.empty_list)]
        rewrite_todo(dav, chores.first, {'DESCRIPTION': 'Done at last'})
        put_task(dav, f'{chores.start_list}one-off.ics', 'one-off')
        token = sign_in(settings)
        eventually(lambda: 'one-off' in snapshot_uids(settings, token))
        # A later checkpoint shows that the reactor has handled the edit and the one-off.
        saved = checkpoint(settings)
        eventually(lambda: checkpoint(settings) != saved)

        assert [set(lines_by_uid(dav, url)) for url in (chores.start_list, chores.empty_list)] == [
            held[0] | {'one-off'},
            held[1],
        ]


def test_completing_through_the_api_does_not_wait_for_a_poll(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client
):
    settings = replace(settings, poll_interval_seconds=60)
    chores = add_chores(settings, dav)
    config = settings.write(tmp_path / 'calcify.toml')

    with calcify_process(port, str(config), tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: checkpoint(settings) is not None)
        url = f'{settings.public_url}/lists/chores/tasks/first/complete'
        response = httpx2.post(url, headers=session_cookie(sign_in(settings)), trust_env=False, timeout=LIMIT_SECONDS)

        assert response.status_code == 200
        eventually(lambda: followed_up(dav, chores), seconds=5)


def test_reopening_through_the_api_removes_only_the_untouched_follow_up(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client
):
    settings = replace(settings, poll_interval_seconds=60)
    chores = add_chores(settings, dav)
    config = settings.write(tmp_path / 'calcify.toml')

    with calcify_process(port, str(config), tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: checkpoint(settings) is not None)
        token = sign_in(settings)
        url = f'{settings.public_url}/lists/chores/tasks/first'
        headers = session_cookie(token)
        completed = httpx2.post(f'{url}/complete', headers=headers, trust_env=False, timeout=LIMIT_SECONDS)
        assert completed.status_code == 200
        eventually(lambda: followed_up(dav, chores), seconds=5)

        _, empty = the_follow_ups(dav, chores)
        uid = todo_properties(empty)['UID']
        # Calcify holds it, so it has read back what it wrote and the edit below is someone else's.
        eventually(lambda: uid in snapshot_titles(settings, token))
        rewrite_todo(dav, objects_by_uid(dav, chores.empty_list)[uid], {'SUMMARY': 'Renamed'})
        headers |= {'If-Match': completed.json()['etag']}
        response = httpx2.post(f'{url}/reopen', headers=headers, trust_env=False, timeout=LIMIT_SECONDS)

        assert response.status_code == 200
        eventually(lambda: not follow_ups(dav, chores.start_list), seconds=5)
        # The list is synced only after the delete is refused.
        eventually(lambda: snapshot_titles(settings, token)[uid] == 'Renamed', seconds=5)
        [kept] = follow_ups(dav, chores.empty_list)
        assert todo_properties(kept)['SUMMARY'] == 'Renamed'


def test_a_deleted_or_cancelled_instance_stops_its_chore(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client
):
    chores = add_chores(settings, dav)
    config = settings.write(tmp_path / 'calcify.toml')
    calendars = (chores.start_list, chores.empty_list)

    def held() -> list[set[str]]:
        return [set(lines_by_uid(dav, url)) for url in calendars]

    def saved_after(at: datetime) -> bool:
        saved = checkpoint(settings)
        return saved is not None and saved > at

    with calcify_process(port, str(config), tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: checkpoint(settings) is not None)
        token = sign_in(settings)
        headers = session_cookie(token)
        complete_object(dav, chores.first)
        eventually(lambda: followed_up(dav, chores))
        start, empty = (todo_properties(lines)['UID'] for lines in the_follow_ups(dav, chores))
        completed = moment(object_lines(dav, chores.first), 'COMPLETED')
        eventually(lambda: saved_after(completed))
        # Calcify holds both, so that their leaving the snapshot below is its handling of what is done to them.
        eventually(lambda: {start, empty} <= snapshot_uids(settings, token))
        before = held()

        [etag] = [task['etag'] for task in snapshot(settings, token)['tasks'] if task['uid'] == start]
        url = f'{settings.public_url}/lists/chores/tasks/{start}'
        response = httpx2.delete(url, headers=headers | {'If-Match': etag}, trust_env=False, timeout=LIMIT_SECONDS)
        assert response.status_code == 204
        rewrite_todo(dav, objects_by_uid(dav, chores.empty_list)[empty], {'STATUS': 'CANCELLED'})

        eventually(lambda: {start, empty}.isdisjoint(snapshot_uids(settings, token)))
        saved = checkpoint(settings)
        assert saved is not None
        eventually(lambda: saved_after(saved))

        assert held() == [before[0] - {start}, before[1]]
        assert todo_properties(lines_by_uid(dav, chores.empty_list)[empty])['STATUS'] == 'CANCELLED'

        # Not running: both templates are there, with no open task of either.
        stopped = snapshot(settings, token)
        assert {template['id'] for template in stopped['templates']} == {'start', 'empty'}
        assert stopped['tasks'] == []

        url = f'{settings.public_url}/templates/start/instances'
        response = httpx2.post(url, json={}, headers=headers, trust_env=False, timeout=LIMIT_SECONDS)

        assert response.status_code == 201
        uid = response.json()['uid']
        [(found, lines)] = [
            (found, lines)
            for found, lines in lines_by_uid(dav, chores.start_list).items()
            if 'X-CALCIFY-TEMPLATE:start' in lines and 'STATUS:COMPLETED' not in lines
        ]
        assert found == uid
        assert 'X-CALCIFY-PREV' not in todo_properties(lines)
        assert uid in snapshot_uids(settings, token)


def test_a_chore_completed_while_stopped_is_followed_up_once(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client
):
    chores = add_chores(settings, dav)
    config = str(settings.write(tmp_path / 'calcify.toml'))

    with calcify_process(port, config, tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: checkpoint(settings) is not None)
        _ = stops(process, signal.SIGTERM)

    complete_object(dav, chores.first)
    with calcify_process(port, config, tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: followed_up(dav, chores))
        _ = stops(process, signal.SIGTERM)

    saved = checkpoint(settings)
    assert saved is not None
    with calcify_process(port, config, tmp_path / 'log') as process:
        assert serves(port, process)
        # A later checkpoint shows that the catch-up and a whole sync are over.
        eventually(lambda: checkpoint(settings) != saved)

        _ = the_follow_ups(dav, chores)


def test_a_template_edit_reaches_the_open_instances_unless_opted_out(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client
):
    settings = replace(settings, poll_interval_seconds=60)
    chores = add_chores(settings, dav)
    with closing(Database(settings.database)) as database:
        empty = database.template('empty')
        assert empty is not None
        database.replace_template(replace(empty, apply_edits_to_open_instances=True))
    put_task(dav, f'{chores.empty_list}second.ics', 'second', 'X-CALCIFY-TEMPLATE:empty')
    config = settings.write(tmp_path / 'calcify.toml')

    with calcify_process(port, str(config), tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: checkpoint(settings) is not None)
        token = sign_in(settings)

        def patch(template_id: str, body: dict[str, object]):
            url = f'{settings.public_url}/templates/{template_id}'
            headers = session_cookie(token)
            response = httpx2.patch(url, json=body, headers=headers, trust_env=False, timeout=LIMIT_SECONDS)
            assert response.status_code == 200

        # First, so that the edit of "Empty" being applied shows that this one was too.
        patch('start', {'summary': 'Started'})
        patch(
            'empty',
            {
                'summary': 'Emptied',
                'schedule': {'kind': 'after_completion', 'interval': 'P1D'},
                'alarm': {'before_due': 'PT15M'},
            },
        )

        def edited() -> list[str]:
            return lines_by_uid(dav, chores.empty_list)['second']

        eventually(lambda: 'SUMMARY:Emptied' in edited(), seconds=5)
        assert any(line.startswith('DUE') for line in edited())
        assert 'BEGIN:VALARM' in edited()
        eventually(lambda: snapshot_titles(settings, token)['second'] == 'Emptied', seconds=5)
        assert 'SUMMARY:first' in object_lines(dav, chores.first)


def test_the_due_day_is_a_day_in_the_timezone_of_the_config(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client
):
    settings = replace(settings, timezone='Asia/Tokyo')
    chores = add_chores(settings, dav, empty_due='P1D')
    config = settings.write(tmp_path / 'calcify.toml')

    with calcify_process(port, str(config), tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: checkpoint(settings) is not None)
        # The 15th in Tokyo, and still the 14th in UTC.
        rewrite_todo(dav, chores.first, {'STATUS': 'COMPLETED', 'COMPLETED': '20270114T200000Z'})
        eventually(lambda: followed_up(dav, chores))

        _, empty = the_follow_ups(dav, chores)

    assert 'DUE;VALUE=DATE:20270116' in empty
