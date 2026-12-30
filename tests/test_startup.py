"""Starting and stopping calcify: its lifespan, mostly as a subprocess under uvicorn."""

import json
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Generator, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import State

import calcify.app
from calcify.api.context import Context
from calcify.db import Database, Identity
from calcify.model.ports import StoreError
from tests.support.api import session_cookie
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import dav_client, make_calendar
from tests.support.process import answers, free_port, running_process
from tests.store.account import put_task
from tests.store.stand_in import DROPPED, Proxy, Reply, serving

CLIENT_SECRET = 'oidc-hunter2'
LIMIT_SECONDS = 30
"""How long to wait for anything that should happen."""


@dataclass(frozen=True)
class Settings:
    """What goes in a test's config file."""

    database: Path
    public_url: str
    caldav: CalDavAccount

    def write(self, path: Path, extra: str = '') -> Path:
        # A JSON string is written the same way in TOML.
        _ = path.write_text(f"""\
database = {json.dumps(str(self.database))}
public_url = "{self.public_url}"
timezone = "America/Los_Angeles"
{extra}
[caldav]
url = {json.dumps(self.caldav.url)}
username = {json.dumps(self.caldav.username)}
password = {json.dumps(self.caldav.password)}
poll_interval_seconds = 1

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
    return replace(settings, caldav=replace(settings.caldav, url=proxy.url))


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


def eventually(condition: Callable[[], bool]):
    deadline = time.monotonic() + LIMIT_SECONDS
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.05)


def sign_in(settings: Settings) -> str:
    """Signs a member in straight into the database of a running calcify."""
    with closing(Database(settings.database)) as database:
        return database.sign_in(Identity('sub-1', 'Dan'))


def snapshot_uids(settings: Settings, token: str) -> set[str]:
    """The UIDs in the first event of a new connection."""
    url = f'{settings.public_url}/events'
    with httpx2.stream('GET', url, headers=session_cookie(token), trust_env=False, timeout=10) as response:
        data = next(line for line in response.iter_lines() if line.startswith('data: '))
    return {task['uid'] for task in json.loads(data.removeprefix('data: '))['tasks']}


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
            cause = 'PROPFIND / failed: AuthorizationError'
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
