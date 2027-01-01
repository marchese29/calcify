"""Starting and stopping calcify: its lifespan, mostly as a subprocess under uvicorn."""

import asyncio
import signal
import socket
import sqlite3
import threading
import time
from collections.abc import AsyncGenerator, Iterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from types import FrameType
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx2
import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import State

import calcify.app
from calcify.api.context import Context
from calcify.db import Database, StoredCheckpoint
from calcify.model.ports import StoreError
from calcify.sources import open_jmap_stream
from calcify.sources.jmap_stream import EventName, JmapStreamError
from tests.support.account import put_task
from tests.support.api import session_cookie
from tests.support.caldav_client import complete_object, make_calendar
from tests.support.calcify_process import (
    CLIENT_SECRET,
    LIMIT_SECONDS,
    STOP_LIMIT_SECONDS,
    Settings,
    behind,
    calcify_process,
    checkpoint,
    eventually,
    failed_start,
    serves,
    sign_in,
    snapshot,
    snapshot_uids,
    stops,
)
from tests.support.chores import add_chores, followed_up
from tests.support.jmap import jmap_url
from tests.support.process import free_port
from tests.support.stand_in import DROPPED, Proxy, Reply, Request, stand_in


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

    def hold(request: Request) -> None:
        if 'sync-collection' in request.body:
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

        def drop(request: Request) -> Reply:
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
        url = f'{settings.public_url}/api/members'
        response = httpx2.get(url, headers=session_cookie(sign_in(settings)), trust_env=False, timeout=LIMIT_SECONDS)

    assert response.status_code == status


def test_the_snapshot_has_the_timezone_in_the_config(tmp_path: Path, port: int, settings: Settings):
    config = replace(settings, timezone='Europe/Paris').write(tmp_path / 'calcify.toml')

    with calcify_process(port, str(config), tmp_path / 'log') as process:
        assert serves(port, process)
        data = snapshot(settings, sign_in(settings))

    assert data['timezone'] == 'Europe/Paris'


def test_only_the_lists_named_in_the_config_are_sent(tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client):
    for name in ('chores', 'errands'):
        put_task(dav, f'{make_calendar(dav, name, name=name.title())}{name}-task.ics', f'{name}-task')
    config = replace(settings, only_lists=('chores',)).write(tmp_path / 'calcify.toml')

    with calcify_process(port, str(config), tmp_path / 'log') as process:
        assert serves(port, process)
        data = snapshot(settings, sign_in(settings))

    assert data['lists'] == [{'id': 'chores', 'name': 'Chores'}]
    assert [task['uid'] for task in data['tasks']] == ['chores-task']


def test_the_timezone_is_the_one_in_the_config(tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch):
    config = replace(settings, timezone='Europe/Paris').write(tmp_path / 'calcify.toml')
    monkeypatch.setenv('CALCIFY_CONFIG', str(config))
    monkeypatch.setattr(calcify.app.app, 'state', State())

    with TestClient(calcify.app.app):
        context: Context = calcify.app.app.state.context

    assert context.timezone == ZoneInfo('Europe/Paris')


@pytest.mark.usefixtures('lifespan_config')
def test_the_api_reads_the_copy_it_streams_and_writes():
    with TestClient(calcify.app.app):
        context: Context = calcify.app.app.state.context

    assert context.reader is context.feed
    assert context.reader is context.writer


STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT)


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
        url = f'{settings.public_url}/api/events'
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

    def hold(request: Request) -> Reply:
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


def test_it_stops_while_a_follow_up_is_being_written(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client, proxy: Proxy
):
    chores = add_chores(settings, dav)
    held = threading.Event()

    def hold_writes(request: Request) -> Reply | None:
        # Only a write of a task sends one, so the polls go on.
        if 'BEGIN:VTODO' not in request.body:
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


@pytest.mark.parametrize('server', ['nothing listens', 'answers 404'])
def test_it_serves_and_polls_when_push_cannot_work(
    tmp_path: Path, port: int, settings: Settings, dav: httpx2.Client, server: str
):
    chores = make_calendar(dav, 'chores')

    with stand_in({'/.well-known/jmap': Reply(404, '')}) as jmap:
        base = jmap.url if server == 'answers 404' else f'http://127.0.0.1:{free_port()}/'
        config = replace(settings, jmap_url=f'{base}.well-known/jmap').write(tmp_path / 'calcify.toml')

        with calcify_process(port, str(config), tmp_path / 'log') as process:
            assert serves(port, process)
            token = sign_in(settings)
            put_task(dav, f'{chores}first.ics', 'first')
            eventually(lambda: 'first' in snapshot_uids(settings, token))
            eventually(lambda: 'JMAP event stream: ' in (tmp_path / 'log').read_text())

            # The source is waiting to connect again.
            _ = stops(process, signal.SIGTERM)

    assert_stopped_cleanly(tmp_path / 'log')


def leave_the_lifespan_with_push(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch, url: str, *, once: str
):
    """Run calcify's lifespan with push from ``url``, and leave it ``once`` a stream is 'open' or has 'failed'."""
    config = replace(settings, jmap_url=url).write(tmp_path / 'calcify.toml')
    monkeypatch.setenv('CALCIFY_CONFIG', str(config))
    monkeypatch.setattr(calcify.app.app, 'state', State())

    async def main():
        reached = {'open': asyncio.Event(), 'failed': asyncio.Event()}

        @asynccontextmanager
        async def watched(url: str, username: str, password: str) -> AsyncGenerator[AsyncGenerator[EventName]]:
            try:
                async with open_jmap_stream(url, username, password) as events:
                    reached['open'].set()
                    yield events
            except JmapStreamError:
                reached['failed'].set()
                raise

        monkeypatch.setattr(calcify.app, 'open_jmap_stream', watched)
        loop = asyncio.get_running_loop()
        async with asyncio.timeout(LIMIT_SECONDS + STOP_LIMIT_SECONDS):
            async with calcify.app.app.router.lifespan_context(calcify.app.app):
                async with asyncio.timeout(LIMIT_SECONDS):
                    _ = await reached[once].wait()
                leaving = loop.time()
        assert loop.time() - leaving < STOP_LIMIT_SECONDS
        assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(main())


def test_no_task_is_left_while_push_waits_to_connect(
    tmp_path: Path, settings: Settings, dav: httpx2.Client, monkeypatch: pytest.MonkeyPatch
):
    _ = make_calendar(dav, 'chores')
    nothing = f'http://127.0.0.1:{free_port()}/.well-known/jmap'

    leave_the_lifespan_with_push(tmp_path, settings, monkeypatch, nothing, once='failed')


@pytest.mark.usefixtures('stalwart_only')
def test_no_task_is_left_with_a_push_stream_open(
    tmp_path: Path, settings: Settings, dav: httpx2.Client, monkeypatch: pytest.MonkeyPatch
):
    _ = make_calendar(dav, 'chores')

    leave_the_lifespan_with_push(tmp_path, settings, monkeypatch, jmap_url(settings.caldav), once='open')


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
