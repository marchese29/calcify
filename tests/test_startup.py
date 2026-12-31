"""Starting and stopping calcify: its lifespan, mostly as a subprocess under uvicorn."""

import asyncio
import json
import os
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Generator, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import FrameType
from typing import Any
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

import httpx2
import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import State

import calcify.app
from calcify.api.context import Context
from calcify.db import Database, Identity, StoredCheckpoint
from calcify.model.duration import CalendarDuration
from calcify.model.ports import StoreError
from calcify.model.tasks import Alarm
from calcify.model.templates import CreateAction, FixedAssignee, NoAssignee, OffsetDue, ScheduleDue
from tests.support.account import put_task
from tests.support.api import a_template, session_cookie
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import (
    complete_object,
    dav_client,
    lines_by_uid,
    make_calendar,
    object_lines,
    objects_by_uid,
    rewrite_todo,
    todo_properties,
)
from tests.support.process import answers, free_port, running_process
from tests.support.stand_in import DROPPED, Proxy, Reply, serving

CLIENT_SECRET = 'oidc-hunter2'
LIMIT_SECONDS = 30
"""How long to wait for anything that should happen."""


@dataclass(frozen=True)
class Settings:
    """What goes in a test's config file."""

    database: Path
    public_url: str
    caldav: CalDavAccount
    timezone: str = 'America/Los_Angeles'
    poll_interval_seconds: int = 1

    def write(self, path: Path, extra: str = '') -> Path:
        # A JSON string is written the same way in TOML.
        _ = path.write_text(f"""\
database = {json.dumps(str(self.database))}
public_url = "{self.public_url}"
timezone = "{self.timezone}"
{extra}
[caldav]
url = {json.dumps(self.caldav.url)}
username = {json.dumps(self.caldav.username)}
password = {json.dumps(self.caldav.password)}
poll_interval_seconds = {self.poll_interval_seconds}

[oidc]
issuer = "http://127.0.0.1:1"
client_id = "calcify"
client_secret = "{CLIENT_SECRET}"
""")
        return path


@pytest.fixture
def port() -> int:
    return free_port()


@pytest.fixture
def settings(tmp_path: Path, port: int, caldav_server: CalDavAccount) -> Settings:
    return Settings(tmp_path / 'calcify.db', f'http://127.0.0.1:{port}', caldav_server)


@pytest.fixture
def dav(caldav_server: CalDavAccount) -> Iterator[httpx2.Client]:
    with dav_client(caldav_server) as client:
        yield client


@pytest.fixture
def proxy(dav: httpx2.Client) -> Iterator[Proxy]:
    """Stands between calcify and the CalDAV server."""
    with serving(Proxy(dav)) as running:
        yield running


def behind(proxy: Proxy, settings: Settings) -> Settings:
    url = urljoin(proxy.url, urlsplit(settings.caldav.url).path)
    return replace(settings, caldav=replace(settings.caldav, url=url))


@contextmanager
def calcify_process(port: int, config: str | None, log: Path) -> Generator[subprocess.Popen[bytes]]:
    """calcify under uvicorn, with ``CALCIFY_CONFIG`` set to ``config``, or unset for None."""
    env = {name: value for name, value in os.environ.items() if name != 'CALCIFY_CONFIG'}
    if config is not None:
        env['CALCIFY_CONFIG'] = config
    command = [sys.executable, '-m', 'uvicorn', 'calcify.app:app', '--host', '127.0.0.1', '--port', str(port)]
    with running_process(command, log, env) as process:
        yield process


def serves(port: int, process: subprocess.Popen[bytes]) -> bool:
    return answers(f'http://127.0.0.1:{port}/', lambda: process.poll() is None)


def failed_start(port: int, config: str | None, log: Path) -> str:
    """The output of a calcify that must give up without ever answering."""
    with calcify_process(port, config, log) as process:
        assert not serves(port, process)
        assert process.wait(LIMIT_SECONDS) != 0
    return log.read_text()


def eventually(condition: Callable[[], bool], seconds: float = LIMIT_SECONDS):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.05)


def sign_in(settings: Settings) -> str:
    """Signs a member in straight into the database of a running calcify."""
    with closing(Database(settings.database)) as database:
        return database.sign_in(Identity('sub-1', 'Dan')).token


def snapshot(settings: Settings, token: str) -> Any:
    """The data of the first event of a new connection."""
    url = f'{settings.public_url}/events'
    with httpx2.stream('GET', url, headers=session_cookie(token), trust_env=False, timeout=10) as response:
        data = next(line for line in response.iter_lines() if line.startswith('data: '))
    return json.loads(data.removeprefix('data: '))


def snapshot_titles(settings: Settings, token: str) -> dict[str, str]:
    """The title of each task, by UID, in a new snapshot."""
    return {task['uid']: task['summary'] for task in snapshot(settings, token)['tasks']}


def snapshot_uids(settings: Settings, token: str) -> set[str]:
    return set(snapshot_titles(settings, token))


@pytest.mark.parametrize('config', [None, ''], ids=['unset', 'empty'])
def test_no_config_variable(tmp_path: Path, port: int, config: str | None):
    # The whole message: the traceback quotes source lines that name the variable too.
    assert 'ConfigError: CALCIFY_CONFIG is unset or empty' in failed_start(port, config, tmp_path / 'log')


def test_a_missing_config_file(tmp_path: Path, port: int):
    path = tmp_path / 'missing.toml'

    output = failed_start(port, str(path), tmp_path / 'log')

    assert f'{path}: cannot be read' in output


def test_an_unknown_key(tmp_path: Path, port: int, settings: Settings):
    path = settings.write(tmp_path / 'calcify.toml', extra='colour = "red"')

    output = failed_start(port, str(path), tmp_path / 'log')

    assert f'{path}: colour: Extra inputs' in output


@pytest.mark.parametrize('failure', ['connection refused', 'password refused', 'no database directory'])
def test_a_start_that_fails(tmp_path: Path, port: int, settings: Settings, failure: str):
    account = settings.caldav
    match failure:
        case 'connection refused':
            broken = replace(settings, caldav=replace(account, url=f'http://127.0.0.1:{free_port()}/'))
            cause = 'PROPFIND / failed: ConnectionError'
        case 'password refused':
            broken = replace(settings, caldav=replace(account, password='caldav-hunter2'))
            cause = f'PROPFIND {urlsplit(account.url).path} failed: AuthorizationError'
        case _:
            broken = replace(settings, database=tmp_path / 'missing' / 'calcify.db')
            cause = 'unable to open database file'
    path = broken.write(tmp_path / 'calcify.toml')

    output = failed_start(port, str(path), tmp_path / 'log')

    assert cause in output
    assert broken.caldav.password not in output
    assert CLIENT_SECRET not in output


def test_nothing_is_served_until_the_first_sync_is_done(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client, proxy: Proxy
):
    for name in ('chores', 'errands'):
        put_task(dav, f'{make_calendar(dav, name)}{name}-task.ics', f'{name}-task')
    held, released = threading.Event(), threading.Event()

    def hold(body: str) -> None:
        if 'sync-collection' in body:
            held.set()
            _ = released.wait(LIMIT_SECONDS)

    proxy.intercept = hold
    config = behind(proxy, settings).write(tmp_path / 'calcify.toml')

    with calcify_process(port, str(config), tmp_path / 'log') as process:
        assert held.wait(LIMIT_SECONDS)
        with pytest.raises(ConnectionRefusedError):
            socket.create_connection(('127.0.0.1', port), timeout=5).close()
        released.set()

        assert serves(port, process)
        assert snapshot_uids(settings, sign_in(settings)) == {'chores-task', 'errands-task'}


def test_later_tasks_arrive_also_after_an_outage(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client, proxy: Proxy
):
    chores = make_calendar(dav, 'chores')
    config = behind(proxy, settings).write(tmp_path / 'calcify.toml')

    with calcify_process(port, str(config), tmp_path / 'log') as process:
        assert serves(port, process)
        token = sign_in(settings)
        put_task(dav, f'{chores}first.ics', 'first')
        eventually(lambda: 'first' in snapshot_uids(settings, token))

        dropped = threading.Event()

        def drop(body: str) -> Reply:
            dropped.set()
            return DROPPED

        proxy.intercept = drop
        assert dropped.wait(LIMIT_SECONDS)
        put_task(dav, f'{chores}second.ics', 'second')
        assert snapshot_uids(settings, token) == {'first'}
        proxy.intercept = lambda _: None

        eventually(lambda: 'second' in snapshot_uids(settings, token))


@pytest.mark.parametrize(('extra', 'status'), [('admin = "dan"', 200), ('', 403)], ids=['admin', 'no admin'])
def test_the_admin_is_the_one_in_the_config(tmp_path: Path, port: int, settings: Settings, extra: str, status: int):
    config = settings.write(tmp_path / 'calcify.toml', extra=extra)

    with calcify_process(port, str(config), tmp_path / 'log') as process:
        assert serves(port, process)
        url = f'{settings.public_url}/members'
        response = httpx2.get(url, headers=session_cookie(sign_in(settings)), trust_env=False, timeout=LIMIT_SECONDS)

    assert response.status_code == status


def test_the_timezone_is_the_one_in_the_config(tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch):
    config = replace(settings, timezone='Europe/Paris').write(tmp_path / 'calcify.toml')
    monkeypatch.setenv('CALCIFY_CONFIG', str(config))
    monkeypatch.setattr(calcify.app.app, 'state', State())

    with TestClient(calcify.app.app):
        context: Context = calcify.app.app.state.context

    assert context.timezone == ZoneInfo('Europe/Paris')


STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT)

STOP_LIMIT_SECONDS = 10
"""How long calcify may take to stop: well under the 30 seconds that a CalDAV request may take."""


def stops(process: subprocess.Popen[bytes], stop_signal: signal.Signals) -> int:
    """Signals calcify and returns its exit status. Fails if it doesn't end by itself."""
    process.send_signal(stop_signal)
    return process.wait(STOP_LIMIT_SECONDS)


def assert_stopped_cleanly(log: Path):
    output = log.read_text()
    assert 'Application shutdown complete' in output
    assert 'Traceback' not in output


@pytest.mark.parametrize('flow', ['quiet', 'busy'])
@pytest.mark.parametrize('stop_signal', STOP_SIGNALS)
def test_it_stops_with_streams_open(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client, stop_signal: signal.Signals, flow: str
):
    chores = make_calendar(dav, 'chores')
    config = settings.write(tmp_path / 'calcify.toml')
    enough = threading.Event()

    def keep_adding():
        number = 0
        while not enough.wait(0.05):
            number += 1
            put_task(dav, f'{chores}{number}.ics', str(number))

    with calcify_process(port, str(config), tmp_path / 'log') as process:
        assert serves(port, process)
        url = f'{settings.public_url}/events'
        cookie = session_cookie(sign_in(settings))
        with (
            httpx2.stream('GET', url, headers=cookie, trust_env=False, timeout=LIMIT_SECONDS) as one,
            httpx2.stream('GET', url, headers=cookie, trust_env=False, timeout=LIMIT_SECONDS) as other,
        ):
            streams = [one.iter_lines(), other.iter_lines()]
            writer = threading.Thread(target=keep_adding)
            if flow == 'busy':
                writer.start()
            try:
                awaited = 'event: task.upserted' if flow == 'busy' else 'event: snapshot'
                for lines in streams:
                    assert awaited in lines

                _ = stops(process, stop_signal)

                for lines in streams:
                    # Raises if the response doesn't end properly.
                    _ = list(lines)
            finally:
                enough.set()
                if writer.ident is not None:
                    writer.join()

    assert_stopped_cleanly(tmp_path / 'log')


def never_answer(proxy: Proxy) -> threading.Event:
    """From now on, requests through the proxy get no answer. The event is set once one is waiting."""
    held = threading.Event()

    def hold(body: str) -> Reply:
        held.set()
        _ = proxy.stopping.wait()
        return DROPPED

    proxy.intercept = hold
    return held


def test_a_stop_during_the_first_sync_abandons_it(tmp_path: Path, port: int, settings: Settings, proxy: Proxy):
    held = never_answer(proxy)
    config = behind(proxy, settings).write(tmp_path / 'calcify.toml')

    with calcify_process(port, str(config), tmp_path / 'log') as process:
        assert held.wait(LIMIT_SECONDS)
        with pytest.raises(ConnectionRefusedError):
            socket.create_connection(('127.0.0.1', port), timeout=5).close()

        assert stops(process, signal.SIGTERM) != 0

    output = (tmp_path / 'log').read_text()
    assert 'StoppedError' in output


def test_it_stops_while_a_poll_waits(tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client, proxy: Proxy):
    _ = make_calendar(dav, 'chores')
    config = behind(proxy, settings).write(tmp_path / 'calcify.toml')

    with calcify_process(port, str(config), tmp_path / 'log') as process:
        assert serves(port, process)
        assert never_answer(proxy).wait(LIMIT_SECONDS)

        _ = stops(process, signal.SIGTERM)

    assert_stopped_cleanly(tmp_path / 'log')


@pytest.fixture
def received() -> Iterator[list[int]]:
    """Stands in for uvicorn's handlers: the signals that reached the handlers from before the lifespan."""
    signals: list[int] = []

    def record(signum: int, frame: FrameType | None):
        signals.append(signum)

    before = {signum: signal.signal(signum, record) for signum in STOP_SIGNALS}
    try:
        yield signals
    finally:
        for signum, handler in before.items():
            _ = signal.signal(signum, handler)


def handlers() -> list[object]:
    return [signal.getsignal(signum) for signum in STOP_SIGNALS]


@pytest.mark.usefixtures('lifespan_config')
def test_signals_are_noted_and_passed_on(dav: httpx2.Client, received: list[int]):
    _ = make_calendar(dav, 'chores')
    before = handlers()

    async def main():
        async with calcify.app.app.router.lifespan_context(calcify.app.app):
            context: Context = calcify.app.app.state.context
            assert not context.stopping.is_set()

            for signum in STOP_SIGNALS:
                signal.raise_signal(signum)

            async with asyncio.timeout(LIMIT_SECONDS):
                _ = await context.stopping.wait()

    asyncio.run(main())

    assert received == list(STOP_SIGNALS)
    assert handlers() == before


@pytest.mark.usefixtures('lifespan_config')
def test_the_handlers_are_put_back_after_a_failed_start(proxy: Proxy, received: list[int]):
    before = handlers()
    proxy.intercept = lambda _: DROPPED

    async def main():
        async with calcify.app.app.router.lifespan_context(calcify.app.app):
            pass

    with pytest.raises(StoreError):
        asyncio.run(main())

    assert handlers() == before


@pytest.mark.usefixtures('lifespan_config')
def test_no_handlers_outside_the_main_thread(dav: httpx2.Client, received: list[int]):
    _ = make_calendar(dav, 'chores')
    before = handlers()

    # TestClient runs the lifespan in a thread of its own.
    with TestClient(calcify.app.app):
        assert handlers() == before


@pytest.fixture
def lifespan_config(tmp_path: Path, settings: Settings, proxy: Proxy, monkeypatch: pytest.MonkeyPatch) -> None:
    """For running the lifespan in this process. ``app`` is shared, so its state is put back afterwards."""
    proxied = behind(proxy, settings)
    monkeypatch.setenv('CALCIFY_CONFIG', str(proxied.write(tmp_path / 'calcify.toml')))
    monkeypatch.setattr(calcify.app.app, 'state', State())


@pytest.mark.usefixtures('lifespan_config')
def test_nothing_is_left_running_or_open(dav: httpx2.Client, proxy: Proxy):
    _ = make_calendar(dav, 'chores')

    with TestClient(calcify.app.app):
        context: Context = calcify.app.app.state.context
        loaded = len(proxy.bodies)
        eventually(lambda: len(proxy.bodies) > loaded)

    stopped = len(proxy.bodies)
    time.sleep(2.5)  # more than two polls
    assert len(proxy.bodies) == stopped
    with pytest.raises(sqlite3.ProgrammingError):
        _ = context.database.members()


@pytest.mark.usefixtures('lifespan_config')
def test_the_database_is_closed_when_the_first_sync_fails(proxy: Proxy, monkeypatch: pytest.MonkeyPatch):
    opened: list[Database] = []

    class Recorded(Database):
        def __init__(self, path: Path):
            super().__init__(path)
            opened.append(self)

    monkeypatch.setattr(calcify.app, 'Database', Recorded)
    proxy.intercept = lambda _: DROPPED

    with pytest.raises(StoreError), TestClient(calcify.app.app):
        pass

    [database] = opened
    with pytest.raises(sqlite3.ProgrammingError):
        _ = database.members()


@dataclass(frozen=True)
class Chores:
    """The lists, templates and member of the dishwasher example, and "Start" as the open instance ``first``."""

    start_list: str
    empty_list: str
    member: str
    first: str
    """The URL of the instance."""


def add_chores(settings: Settings, dav: httpx2.Client, empty_due: str = 'PT4H') -> Chores:
    start_list, empty_list = make_calendar(dav, 'chores'), make_calendar(dav, 'kitchen')
    with closing(Database(settings.database)) as database:
        member = database.sign_in(Identity('sub-1', 'Dan')).member.id
        empty = replace(a_template('empty', 'Empty'), list_id='kitchen', alarm=Alarm(CalendarDuration.parse('PT0S')))
        start = replace(
            a_template('start', 'Start'),
            on_completed=(
                CreateAction('start', ScheduleDue(), None, NoAssignee()),
                CreateAction('empty', OffsetDue(CalendarDuration.parse(empty_due)), None, FixedAssignee(member)),
            ),
        )
        database.add_template(start)
        database.add_template(empty)
    first = f'{start_list}first.ics'
    put_task(dav, first, 'first', 'X-CALCIFY-TEMPLATE:start')
    return Chores(start_list, empty_list, member, first)


def checkpoint(settings: Settings) -> datetime | None:
    with closing(Database(settings.database)) as database:
        return database.load_checkpoint()


def follow_ups(dav: httpx2.Client, calendar: str) -> list[list[str]]:
    """The lines of each task in the list that follows ``first``."""
    return [lines for lines in lines_by_uid(dav, calendar).values() if 'X-CALCIFY-PREV:first' in lines]


def followed_up(dav: httpx2.Client, chores: Chores) -> bool:
    """Whether both follow-ups of ``first`` are on the server."""
    return bool(follow_ups(dav, chores.start_list) and follow_ups(dav, chores.empty_list))


def the_follow_ups(dav: httpx2.Client, chores: Chores) -> tuple[list[str], list[str]]:
    """The one follow-up of each template, both open."""
    [start] = follow_ups(dav, chores.start_list)
    [empty] = follow_ups(dav, chores.empty_list)
    assert 'STATUS:COMPLETED' not in start + empty
    return start, empty


def moment(lines: list[str], name: str) -> datetime:
    """The time in the property, which is in UTC or names its zone."""
    [line] = [line for line in lines if re.match(f'{name}[;:]', line)]
    head, _, value = line.partition(':')
    zone = ZoneInfo(head.partition('TZID=')[2]) if 'TZID=' in head else UTC
    return datetime.strptime(value.removesuffix('Z'), '%Y%m%dT%H%M%S').replace(tzinfo=zone)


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


def test_it_stops_while_a_follow_up_is_being_written(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client, proxy: Proxy
):
    chores = add_chores(settings, dav)
    held = threading.Event()

    def hold_writes(body: str) -> Reply | None:
        # Only a write of a task sends one, so the polls go on.
        if 'BEGIN:VTODO' not in body:
            return None
        held.set()
        _ = proxy.stopping.wait()
        return DROPPED

    proxy.intercept = hold_writes
    config = behind(proxy, settings).write(tmp_path / 'calcify.toml')

    with calcify_process(port, str(config), tmp_path / 'log') as process:
        assert serves(port, process)
        eventually(lambda: checkpoint(settings) is not None)
        complete_object(dav, chores.first)
        assert held.wait(LIMIT_SECONDS)

        _ = stops(process, signal.SIGTERM)

    assert_stopped_cleanly(tmp_path / 'log')


@pytest.mark.parametrize('load_fails', [False, True], ids=['running', 'waiting to run again'])
@pytest.mark.usefixtures('lifespan_config')
def test_no_task_is_left_after_the_lifespan(
    settings: Settings, dav: httpx2.Client, monkeypatch: pytest.MonkeyPatch, load_fails: bool
):
    _ = make_calendar(dav, 'chores')
    loaded = threading.Event()

    class Watched(StoredCheckpoint):
        async def load(self) -> datetime | None:
            loaded.set()
            if load_fails:
                raise RuntimeError('no checkpoint today')
            return await super().load()

    monkeypatch.setattr(calcify.app, 'StoredCheckpoint', Watched)

    async def main():
        async with calcify.app.app.router.lifespan_context(calcify.app.app):
            context: Context = calcify.app.app.state.context
            async with asyncio.timeout(LIMIT_SECONDS):
                while not (loaded.is_set() and (load_fails or checkpoint(settings) is not None)):
                    await asyncio.sleep(0.05)
        assert asyncio.all_tasks() == {asyncio.current_task()}
        with pytest.raises(sqlite3.ProgrammingError):
            _ = context.database.members()

    asyncio.run(main())


@pytest.mark.usefixtures('lifespan_config')
def test_a_reactor_that_cannot_start_is_run_again(
    settings: Settings, dav: httpx2.Client, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    chores = add_chores(settings, dav)
    failed = threading.Event()

    class FailsOnce(StoredCheckpoint):
        async def load(self) -> datetime | None:
            if not failed.is_set():
                failed.set()
                raise RuntimeError('no checkpoint today')
            return await super().load()

    monkeypatch.setattr(calcify.app, 'StoredCheckpoint', FailsOnce)
    monkeypatch.setattr(calcify.app, 'REACTOR_RETRY_SECONDS', 0.5)

    with TestClient(calcify.app.app) as client:
        assert client.get('/').status_code == 200
        eventually(lambda: checkpoint(settings) is not None)
        complete_object(dav, chores.first)

        eventually(lambda: followed_up(dav, chores))

    [record] = [record for record in caplog.records if record.name == 'calcify.app']
    assert record.exc_info is not None
    assert str(record.exc_info[1]) == 'no checkpoint today'
