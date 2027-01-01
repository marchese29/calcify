"""What chores do, with calcify run as a process."""

import signal
import subprocess
import threading
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import httpx2
import pytest

from calcify.db import Database
from calcify.model.templates import CalendarSchedule, CreateAction, SameDay, ScheduleDue
from tests.support.account import TIMEZONE, put_task
from tests.support.api import a_template, session_cookie
from tests.support.caldav_client import (
    complete_object,
    delete_object,
    lines_by_uid,
    make_calendar,
    object_lines,
    objects_by_uid,
    reopen_object,
    rewrite_todo,
    todo_properties,
)
from tests.support.calcify_process import (
    LIMIT_SECONDS,
    Settings,
    behind,
    calcify_process,
    checkpoint,
    eventually,
    serves,
    sign_in,
    snapshot,
    snapshot_titles,
    snapshot_uids,
    stops,
    wait_for_checkpoint_after,
)
from tests.support.chores import Chores, add_chores, follow_up_etags, follow_ups, followed_up, moment, the_follow_ups
from tests.support.outage import Outage
from tests.support.stand_in import DROPPED, Proxy, Reply, Request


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
        url = f'{settings.public_url}/api/lists/chores/tasks/first/complete'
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
        url = f'{settings.public_url}/api/lists/chores/tasks/first'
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

    with calcify_process(port, str(config), tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: checkpoint(settings) is not None)
        token = sign_in(settings)
        headers = session_cookie(token)
        complete_object(dav, chores.first)
        eventually(lambda: followed_up(dav, chores))
        start, empty = (todo_properties(lines)['UID'] for lines in the_follow_ups(dav, chores))
        completed = moment(object_lines(dav, chores.first), 'COMPLETED')
        wait_for_checkpoint_after(settings, completed)
        # Calcify holds both, so that their leaving the snapshot below is its handling of what is done to them.
        eventually(lambda: {start, empty} <= snapshot_uids(settings, token))
        before = held()

        [etag] = [task['etag'] for task in snapshot(settings, token)['tasks'] if task['uid'] == start]
        url = f'{settings.public_url}/api/lists/chores/tasks/{start}'
        response = httpx2.delete(url, headers=headers | {'If-Match': etag}, trust_env=False, timeout=LIMIT_SECONDS)
        assert response.status_code == 204
        rewrite_todo(dav, objects_by_uid(dav, chores.empty_list)[empty], {'STATUS': 'CANCELLED'})

        eventually(lambda: {start, empty}.isdisjoint(snapshot_uids(settings, token)))
        wait_for_checkpoint_after(settings)

        assert held() == [before[0] - {start}, before[1]]
        assert todo_properties(lines_by_uid(dav, chores.empty_list)[empty])['STATUS'] == 'CANCELLED'

        # Not running: both templates are there, with no open task of either.
        stopped = snapshot(settings, token)
        assert {template['id'] for template in stopped['templates']} == {'start', 'empty'}
        assert stopped['tasks'] == []

        url = f'{settings.public_url}/api/templates/start/instances'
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


def test_doing_a_stopped_chore_once_leaves_it_stopped(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client
):
    chores = add_chores(settings, dav)
    delete_object(dav, chores.first)
    again = CreateAction('plants', ScheduleDue(), None)
    with closing(Database(settings.database)) as database:
        database.add_template(replace(a_template('plants'), list_id='kitchen', on_completed=(again,)))
    plants = f'{chores.empty_list}plants.ics'
    put_task(dav, plants, 'plants', 'X-CALCIFY-TEMPLATE:plants')
    config = settings.write(tmp_path / 'calcify.toml')

    def followers(calendar: str, uid: str) -> list[list[str]]:
        return [lines for lines in lines_by_uid(dav, calendar).values() if f'X-CALCIFY-PREV:{uid}' in lines]

    with calcify_process(port, str(config), tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: checkpoint(settings) is not None)
        token = sign_in(settings)
        url = f'{settings.public_url}/api/templates/start/instances'
        headers = session_cookie(token)
        response = httpx2.post(url, json={'one_time': True}, headers=headers, trust_env=False, timeout=LIMIT_SECONDS)
        assert response.status_code == 201
        once = response.json()['uid']

        complete_object(dav, objects_by_uid(dav, chores.start_list)[once])
        # Calcify has seen it, so the next completion is handled after this one.
        eventually(lambda: once not in snapshot_uids(settings, token))
        complete_object(dav, plants)
        eventually(lambda: bool(followers(chores.empty_list, 'plants')))

        assert set(lines_by_uid(dav, chores.start_list)) == {once}
        assert followers(chores.empty_list, once) == []


def test_a_chore_without_a_first_date_gets_one_when_another_chore_makes_it(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client
):
    chores = make_calendar(dav, 'chores')
    every_four_weeks = replace(
        a_template('b', 'B'),
        schedule=CalendarSchedule('FREQ=WEEKLY;INTERVAL=4', None),
        due_rule=SameDay(),
        on_completed=(CreateAction('b', ScheduleDue(), None),),
    )
    with closing(Database(settings.database)) as database:
        database.add_template(replace(a_template('a', 'A'), on_completed=(CreateAction('b', ScheduleDue(), None),)))
        database.add_template(every_four_weeks)
    config = settings.write(tmp_path / 'calcify.toml')

    with calcify_process(port, str(config), tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: checkpoint(settings) is not None)
        token = sign_in(settings)
        url = f'{settings.public_url}/api/templates/a/instances'
        headers = session_cookie(token)
        response = httpx2.post(url, json={}, headers=headers, trust_env=False, timeout=LIMIT_SECONDS)
        assert response.status_code == 201

        def made_of_b() -> dict[str, str]:
            """The URL of each open instance of B, by UID."""
            held = lines_by_uid(dav, chores)
            urls = objects_by_uid(dav, chores)
            return {
                uid: urls[uid]
                for uid, lines in held.items()
                if 'X-CALCIFY-TEMPLATE:b' in lines and 'STATUS:COMPLETED' not in lines
            }

        def shown() -> tuple[str | None, dict[str, str]]:
            """B's first date, and the due date of each open task of B, as a new stream shows them."""
            data = snapshot(settings, token)
            [template] = [template for template in data['templates'] if template['id'] == 'b']
            dues = {task['uid']: task['due'] for task in data['tasks'] if task['template_id'] == 'b'}
            return template['schedule']['starts'], dues

        first = objects_by_uid(dav, chores)[response.json()['uid']]
        complete_object(dav, first)
        eventually(lambda: len(made_of_b()) == 1)
        starts = moment(object_lines(dav, first), 'COMPLETED').astimezone(TIMEZONE).date()
        [(uid, instance)] = made_of_b().items()
        eventually(lambda: uid in shown()[1])
        assert shown() == (starts.isoformat(), {uid: (starts + timedelta(weeks=4)).isoformat()})

        complete_object(dav, instance)
        eventually(lambda: made_of_b().keys() - {uid} != set())
        [following] = made_of_b()
        eventually(lambda: following in shown()[1])
        assert shown() == (starts.isoformat(), {following: (starts + timedelta(weeks=8)).isoformat()})


def add_instance_that_takes_edits(settings: Settings, dav: httpx2.Client, chores: Chores) -> str:
    """Turns on applying edits for "Empty" and gives it an open instance, ``second``, with no due date: its URL."""
    with closing(Database(settings.database)) as database:
        empty = database.template('empty')
        assert empty is not None
        database.replace_template(replace(empty, apply_edits_to_open_instances=True))
    url = f'{chores.empty_list}second.ics'
    put_task(dav, url, 'second', 'X-CALCIFY-TEMPLATE:empty')
    return url


EMPTY_EDIT: dict[str, object] = {
    'summary': 'Emptied',
    'schedule': {'kind': 'after_completion', 'interval': 'P1D'},
    'due_rule': {'kind': 'same_day'},
    'alarm': {'before_due': 'PT15M'},
}
"""A new title, a schedule, a due rule and an alarm."""


def patch_template(settings: Settings, token: str, template_id: str, body: dict[str, object]):
    url = f'{settings.public_url}/api/templates/{template_id}'
    headers = session_cookie(token)
    response = httpx2.patch(url, json=body, headers=headers, trust_env=False, timeout=LIMIT_SECONDS)
    assert response.status_code == 200


def test_a_template_edit_reaches_the_open_instances_unless_opted_out(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client
):
    settings = replace(settings, poll_interval_seconds=60)
    chores = add_chores(settings, dav)
    add_instance_that_takes_edits(settings, dav, chores)
    config = settings.write(tmp_path / 'calcify.toml')

    with calcify_process(port, str(config), tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: checkpoint(settings) is not None)
        token = sign_in(settings)

        # First, so that the edit of "Empty" being applied shows that this one was too.
        patch_template(settings, token, 'start', {'summary': 'Started'})
        patch_template(settings, token, 'empty', EMPTY_EDIT)

        def edited() -> list[str]:
            return lines_by_uid(dav, chores.empty_list)['second']

        eventually(lambda: 'SUMMARY:Emptied' in edited(), seconds=5)
        assert any(line.startswith('DUE') for line in edited())
        assert 'BEGIN:VALARM' in edited()
        eventually(lambda: snapshot_titles(settings, token)['second'] == 'Emptied', seconds=5)
        assert 'SUMMARY:first' in object_lines(dav, chores.first)


def test_a_skip_taken_back_removes_the_instance_a_template_edit_has_renamed(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client
):
    settings = replace(settings, poll_interval_seconds=60)
    chores = add_chores(settings, dav)
    with closing(Database(settings.database)) as database:
        start = database.template('start')
        assert start is not None
        database.replace_template(replace(start, apply_edits_to_open_instances=True))
    config = settings.write(tmp_path / 'calcify.toml')

    with calcify_process(port, str(config), tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: checkpoint(settings) is not None)
        token = sign_in(settings)
        url = f'{settings.public_url}/api/lists/chores/tasks/first'
        headers = session_cookie(token)
        skipped = httpx2.post(f'{url}/skip', headers=headers, trust_env=False, timeout=LIMIT_SECONDS)
        assert skipped.status_code == 200
        uid = skipped.json()['next']['uid']

        patch_template(settings, token, 'start', {'summary': 'Started'})

        def made() -> list[str]:
            return lines_by_uid(dav, chores.start_list)[uid]

        eventually(lambda: 'SUMMARY:Started' in made(), seconds=5)
        # Calcify holds it, so the write is over.
        eventually(lambda: snapshot_titles(settings, token)[uid] == 'Started', seconds=5)
        headers |= {'If-Match': skipped.json()['etag']}
        response = httpx2.post(f'{url}/unskip', headers=headers, trust_env=False, timeout=LIMIT_SECONDS)

        assert response.status_code == 200
        assert uid not in objects_by_uid(dav, chores.start_list)
        assert 'STATUS:NEEDS-ACTION' in object_lines(dav, chores.first)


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


@pytest.mark.parametrize(
    ('stored', 'stop_signal'),
    [(False, signal.SIGTERM), (False, signal.SIGKILL), (True, signal.SIGKILL)],
    ids=['lost-SIGTERM', 'lost-SIGKILL', 'stored-SIGKILL'],
)
def test_a_stop_between_the_two_creates_leaves_one_follow_up_of_each(
    tmp_path: Path,
    port: int,
    settings: Settings,
    dav: httpx2.Client,
    proxy: Proxy,
    stored: bool,
    stop_signal: signal.Signals,
):
    chores = add_chores(settings, dav)
    held = threading.Event()

    def hold_the_create_of_empty(request: Request) -> Reply | None:
        if request.method != 'PUT' or '/kitchen/' not in request.path:
            return None
        if stored:
            assert proxy.forward(request).status == 201
        held.set()
        _ = proxy.stopping.wait()
        return DROPPED

    proxy.intercept = hold_the_create_of_empty
    config = str(behind(proxy, settings).write(tmp_path / 'calcify.toml'))

    with calcify_process(port, config, tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: checkpoint(settings) is not None)
        complete_object(dav, chores.first)
        assert held.wait(LIMIT_SECONDS)

        assert len(follow_ups(dav, chores.start_list)) == 1
        assert len(follow_ups(dav, chores.empty_list)) == (1 if stored else 0)
        before = follow_up_etags(dav, chores)
        _ = stops(process, stop_signal)

    proxy.intercept = lambda _: None
    with calcify_process(port, config, tmp_path / 'log') as process:
        assert serves(port, process)
        wait_for_checkpoint_after(settings)

        _ = the_follow_ups(dav, chores)
        assert before.items() <= follow_up_etags(dav, chores).items()


def test_un_completing_after_a_restart_takes_back_only_what_was_created_since(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client
):
    chores = add_chores(settings, dav)
    config = str(settings.write(tmp_path / 'calcify.toml'))

    def reopen():
        """Reopens ``first``, and waits until the reactor has handled that."""
        reopen_object(dav, chores.first)
        token = sign_in(settings)
        # A snapshot holds only the open tasks.
        eventually(lambda: 'first' in snapshot_uids(settings, token))
        wait_for_checkpoint_after(settings)

    with calcify_process(port, config, tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: checkpoint(settings) is not None)
        complete_object(dav, chores.first)
        eventually(lambda: followed_up(dav, chores))
        completed = moment(object_lines(dav, chores.first), 'COMPLETED')
        wait_for_checkpoint_after(settings, completed)
        _ = stops(process, signal.SIGTERM)

    before = follow_up_etags(dav, chores)
    with calcify_process(port, config, tmp_path / 'log') as process:
        assert serves(port, process)
        # The reactor follows changes again, so it sees the reopening as one.
        wait_for_checkpoint_after(settings)

        reopen()

        assert follow_up_etags(dav, chores) == before

        complete_object(dav, chores.first)
        again = moment(object_lines(dav, chores.first), 'COMPLETED')
        assert again != completed
        wait_for_checkpoint_after(settings, again)

        for calendar in (chores.start_list, chores.empty_list):
            found = follow_ups(dav, calendar)
            assert len(found) == 2
            assert all('STATUS:COMPLETED' not in lines for lines in found)

        reopen()

        assert follow_up_etags(dav, chores) == before


@pytest.mark.parametrize('running', [True, False], ids=['while running', 'while stopped'])
def test_a_chore_stopped_by_a_delete_stays_stopped_after_a_restart(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client, running: bool
):
    chores = add_chores(settings, dav)
    config = str(settings.write(tmp_path / 'calcify.toml'))

    def delete_the_next_start() -> None:
        [start] = follow_ups(dav, chores.start_list)
        delete_object(dav, objects_by_uid(dav, chores.start_list)[todo_properties(start)['UID']])

    with calcify_process(port, config, tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: checkpoint(settings) is not None)
        complete_object(dav, chores.first)
        eventually(lambda: followed_up(dav, chores))
        wait_for_checkpoint_after(settings, moment(object_lines(dav, chores.first), 'COMPLETED'))
        empty = lines_by_uid(dav, chores.empty_list)
        if running:
            delete_the_next_start()
            # A sync that began after the delete has been handled.
            wait_for_checkpoint_after(settings)
        _ = stops(process, signal.SIGTERM)

    if not running:
        delete_the_next_start()
    with calcify_process(port, config, tmp_path / 'log') as process:
        assert serves(port, process)
        wait_for_checkpoint_after(settings)

        # The completed one is all there is in its list.
        assert set(lines_by_uid(dav, chores.start_list)) == {'first'}
        assert lines_by_uid(dav, chores.empty_list) == empty


def stops_after_a_clean_run(process: subprocess.Popen[bytes], log: Path):
    """Stops a calcify that must still be running, and must have logged no traceback."""
    assert process.poll() is None
    _ = stops(process, signal.SIGTERM)
    assert 'Traceback' not in log.read_text()


@pytest.mark.parametrize('stored', [False, True], ids=['lost', 'answer-lost'])
def test_a_trigger_during_an_outage_creates_one_follow_up_of_each(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client, proxy: Proxy, stored: bool
):
    chores = add_chores(settings, dav)
    outage = Outage(proxy, settings, lambda request: request.method == 'PUT', stored=stored)
    proxy.intercept = outage.intercept
    config = str(behind(proxy, settings).write(tmp_path / 'calcify.toml'))

    with calcify_process(port, config, tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: checkpoint(settings) is not None)
        complete_object(dav, chores.first)
        completed = moment(object_lines(dav, chores.first), 'COMPLETED')
        eventually(outage.outlasted_a_second_try)

        assert len(follow_ups(dav, chores.start_list)) == (1 if stored else 0)
        assert not follow_ups(dav, chores.empty_list)
        assert checkpoint(settings) == outage.saved
        proxy.intercept = lambda _: None
        wait_for_checkpoint_after(settings)

        _, empty = the_follow_ups(dav, chores)
        assert moment(empty, 'DUE') == completed + timedelta(hours=4)
        stops_after_a_clean_run(process, tmp_path / 'log')


@pytest.mark.parametrize('stored', [False, True], ids=['lost', 'answer-lost'])
def test_an_un_completing_during_an_outage_takes_both_follow_ups_back(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client, proxy: Proxy, stored: bool
):
    chores = add_chores(settings, dav)
    outage = Outage(proxy, settings, lambda request: request.method == 'DELETE', stored=stored)
    proxy.intercept = outage.intercept
    config = str(behind(proxy, settings).write(tmp_path / 'calcify.toml'))

    with calcify_process(port, config, tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: checkpoint(settings) is not None)
        complete_object(dav, chores.first)
        eventually(lambda: followed_up(dav, chores))
        reopen_object(dav, chores.first)
        eventually(outage.outlasted_a_second_try)

        left = follow_ups(dav, chores.start_list) + follow_ups(dav, chores.empty_list)
        assert len(left) == (1 if stored else 2)
        proxy.intercept = lambda _: None
        wait_for_checkpoint_after(settings)

        assert set(lines_by_uid(dav, chores.start_list)) == {'first'}
        assert not lines_by_uid(dav, chores.empty_list)
        assert 'STATUS:NEEDS-ACTION' in object_lines(dav, chores.first)
        stops_after_a_clean_run(process, tmp_path / 'log')


def test_a_follow_up_renamed_during_an_outage_is_not_taken_back(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client, proxy: Proxy
):
    chores = add_chores(settings, dav)
    outage = Outage(proxy, settings, lambda request: request.method == 'DELETE')
    proxy.intercept = outage.intercept
    config = str(behind(proxy, settings).write(tmp_path / 'calcify.toml'))

    with calcify_process(port, config, tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: checkpoint(settings) is not None)
        complete_object(dav, chores.first)
        eventually(lambda: followed_up(dav, chores))
        uid = todo_properties(the_follow_ups(dav, chores)[1])['UID']
        reopen_object(dav, chores.first)
        eventually(outage.outlasted_a_second_try)

        rewrite_todo(dav, objects_by_uid(dav, chores.empty_list)[uid], {'SUMMARY': 'Renamed'})
        proxy.intercept = lambda _: None
        wait_for_checkpoint_after(settings)

        assert not follow_ups(dav, chores.start_list)
        [kept] = follow_ups(dav, chores.empty_list)
        assert todo_properties(kept)['SUMMARY'] == 'Renamed'
        stops_after_a_clean_run(process, tmp_path / 'log')


def test_a_template_edit_during_an_outage_reaches_the_instance_as_it_then_is(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client, proxy: Proxy
):
    chores = add_chores(settings, dav)
    instance = add_instance_that_takes_edits(settings, dav, chores)

    def reads_to_write(request: Request) -> bool:
        # The write of an instance begins by reading it. A poll that fails gets no further than its sync report.
        return request.method == 'REPORT' and '/kitchen/' in request.path and 'calendar-multiget' in request.body

    # Begun by hand: the polls before it read the instance in the same way.
    outage = Outage(proxy, settings, reads_to_write)
    config = str(behind(proxy, settings).write(tmp_path / 'calcify.toml'))

    with calcify_process(port, config, tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: checkpoint(settings) is not None)
        token = sign_in(settings)
        outage.begin()
        proxy.intercept = outage.intercept
        patch_template(settings, token, 'empty', EMPTY_EDIT)
        eventually(outage.outlasted_a_second_try)

        rewrite_todo(dav, instance, {'LOCATION': 'Kitchen'})
        proxy.intercept = lambda _: None
        wait_for_checkpoint_after(settings)

        edited = object_lines(dav, instance)
        assert {'SUMMARY:Emptied', 'LOCATION:Kitchen', 'BEGIN:VALARM'} <= set(edited)
        assert any(line.startswith('DUE') for line in edited)
        stops_after_a_clean_run(process, tmp_path / 'log')


def test_a_follow_up_calcify_knows_to_be_renamed_is_not_taken_back(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client
):
    chores = add_chores(settings, dav)
    config = str(settings.write(tmp_path / 'calcify.toml'))

    with calcify_process(port, config, tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: checkpoint(settings) is not None)
        token = sign_in(settings)
        complete_object(dav, chores.first)
        eventually(lambda: followed_up(dav, chores))
        uid = todo_properties(the_follow_ups(dav, chores)[1])['UID']
        # Calcify holds it, so it has read back what it wrote and the edit below is someone else's.
        eventually(lambda: uid in snapshot_titles(settings, token))
        rewrite_todo(dav, objects_by_uid(dav, chores.empty_list)[uid], {'SUMMARY': 'Renamed'})
        eventually(lambda: snapshot_titles(settings, token)[uid] == 'Renamed')
        reopen_object(dav, chores.first)
        wait_for_checkpoint_after(settings)

        assert not follow_ups(dav, chores.start_list)
        # `follow_ups` finds it by its X-CALCIFY-PREV.
        [kept] = follow_ups(dav, chores.empty_list)
        assert todo_properties(kept)['SUMMARY'] == 'Renamed'
