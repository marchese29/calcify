"""The test CalDAV server, driven over plain HTTP as another client would."""

import os
import socket
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx2
import pytest

from tests.support.caldav import CalDavAccount, CalDavServerError
from tests.support.caldav_client import (
    CALDAV,
    calendar_home,
    calendars,
    dav_client,
    make_calendar,
    propfind,
    put_object,
    sync,
)
from tests.support.process import free_port
from tests.support.radicale import radicale_process, radicale_server
from tests.support.stand_in import Reply, stand_in
from tests.support.stalwart import StalwartServer, stalwart_server


@pytest.fixture
def client(caldav_server: CalDavAccount) -> Iterator[httpx2.Client]:
    with dav_client(caldav_server) as client:
        yield client


def _put_task(client: httpx2.Client, url: str, uid: str, summary: str) -> None:
    lines = [
        'BEGIN:VTODO',
        f'UID:{uid}',
        'DTSTAMP:20261229T000000Z',
        f'SUMMARY:{summary}',
        'X-CALCIFY-TEMPLATE:template-1',
        'END:VTODO',
    ]
    put_object(client, url, lines)


def test_discovery_finds_an_empty_calendar_home(client: httpx2.Client) -> None:
    assert calendars(client) == {}


def test_task_round_trips_with_its_custom_property(client: httpx2.Client) -> None:
    task_list = make_calendar(client, 'chores')
    url = urljoin(task_list, 'file-name.ics')
    _put_task(client, url, uid='a-different-uid', summary='Water plants')

    response = client.get(url)

    assert response.status_code == 200
    assert response.headers['ETag']
    lines = response.text.splitlines()
    assert 'UID:a-different-uid' in lines
    assert 'X-CALCIFY-TEMPLATE:template-1' in lines
    components = propfind(client, task_list, '<c:supported-calendar-component-set/>')
    assert [component.get('name') for component in components.iter(f'{CALDAV}comp')] == ['VTODO']


def test_sync_names_what_changed_since_the_token(client: httpx2.Client) -> None:
    task_list = make_calendar(client, 'chores')
    edited, deleted, untouched = (urljoin(task_list, f'{name}.ics') for name in ('edited', 'deleted', 'untouched'))
    for url in (edited, deleted, untouched):
        _put_task(client, url, uid=url.rsplit('/', 1)[-1], summary='Before')
    _, token = sync(client, task_list, token='')

    response = client.put(edited, content=client.get(edited).text.replace('Before', 'After'))
    assert response.is_success, response.text
    assert client.delete(deleted).is_success

    changed, _ = sync(client, task_list, token)

    assert sorted(changed) == sorted(urlsplit(url).path for url in (edited, deleted))


@pytest.mark.parametrize('password', [None, 'wrong'])
def test_bad_credentials_are_refused(caldav_server: CalDavAccount, password: str | None) -> None:
    auth = None if password is None else (caldav_server.username, password)

    response = httpx2.request('PROPFIND', caldav_server.url, auth=auth, trust_env=False)

    assert response.status_code == 401


def test_many_requests_without_credentials_are_not_rate_limited(caldav_server: CalDavAccount) -> None:
    # Calcify's client sends its first request without credentials, and a test run opens many clients.
    with httpx2.Client(trust_env=False) as client:
        statuses = {client.request('PROPFIND', caldav_server.url).status_code for _ in range(101)}

    assert statuses == {401}


def test_accounts_are_separate(new_caldav_account: Callable[[], CalDavAccount]) -> None:
    first, second = new_caldav_account(), new_caldav_account()
    assert first.username != second.username
    with dav_client(first) as first_client, dav_client(second) as second_client:
        task_list = make_calendar(first_client, 'chores')

        assert list(calendars(first_client)) == [urlsplit(task_list).path]
        assert calendar_home(second_client) != calendar_home(first_client)
        assert calendars(second_client) == {}
        assert second_client.get(task_list).status_code in (403, 404)


def test_password_is_left_out_of_the_repr(caldav_server: CalDavAccount) -> None:
    assert caldav_server.password not in repr(caldav_server)


def test_server_that_exits_on_startup_reports_its_output(tmp_path: Path) -> None:
    config = tmp_path / 'config'
    _ = config.write_text('[auth]\ntype = no-such-type\n')

    with pytest.raises(CalDavServerError, match='no-such-type'):
        with radicale_process(config, f'http://127.0.0.1:{free_port()}/'):
            pass


def _stand_in_docker(directory: Path, script: str) -> None:
    """Put `script` in `directory` as a `docker` command."""
    docker = directory / 'docker'
    _ = docker.write_text(script)
    docker.chmod(0o755)


@pytest.mark.parametrize('docker', [None, '#!/bin/sh\necho "no daemon" >&2\nexit 1\n'], ids=['missing', 'failing'])
def test_stalwart_without_a_working_docker_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, docker: str | None
) -> None:
    if docker is not None:
        _stand_in_docker(tmp_path, docker)
    monkeypatch.setenv('PATH', str(tmp_path))

    with pytest.raises(CalDavServerError, match='Docker'):
        with stalwart_server():
            pass


def test_stalwart_that_exits_on_startup_reports_its_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _stand_in_docker(
        tmp_path,
        """\
#!/bin/sh
case "$1" in
    inspect) echo false ;;
    logs) echo 'logged-to-stderr' >&2 ;;
esac
""",
    )
    monkeypatch.setenv('PATH', str(tmp_path))

    with pytest.raises(CalDavServerError, match='logged-to-stderr'):
        with stalwart_server():
            pass


def test_setting_that_stalwart_refuses_names_the_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _stand_in_docker(
        tmp_path,
        """\
#!/bin/sh
case "$1" in
    inspect) echo true ;;
    run) echo 'hostname: required' >&2; exit 1 ;;
esac
""",
    )
    monkeypatch.setenv('PATH', str(tmp_path))

    with stand_in({'/': Reply(200, '')}) as answering:
        monkeypatch.setattr('tests.support.stalwart.free_port', lambda: answering.server_port)
        with pytest.raises(CalDavServerError, match='Stalwart refused `update Bootstrap`:\nhostname: required'):
            with stalwart_server():
                pass


@pytest.mark.parametrize(
    ('status', 'answer', 'reason'),
    [
        (
            200,
            '{"methodResponses":[["x:Account/set",{"notCreated":{"new":{"description":"Password is too weak"}}},"0"]]}',
            'Password is too weak',
        ),
        (200, '{"methodResponses":[["error",{"type":"forbidden"},"0"]]}', 'forbidden'),
        (401, '{"detail":"You have to authenticate first."}', 'authenticate first'),
    ],
    ids=['account', 'method', 'credentials'],
)
def test_account_that_stalwart_refuses_says_why(status: int, answer: str, reason: str) -> None:
    with stand_in({'/jmap': Reply(status, answer, 'application/json')}) as api:
        server = StalwartServer(urljoin(api.url, '/dav/cal/'), 'container', 'domain', 'password')

        with pytest.raises(CalDavServerError, match=rf'refused to create an account \({status}\):\n.*{reason}'):
            _ = server.add_account()


def test_account_from_a_stalwart_that_is_gone_says_so() -> None:
    server = StalwartServer(f'http://127.0.0.1:{free_port()}/dav/cal/', 'container', 'domain', 'password')

    with pytest.raises(CalDavServerError, match='Stalwart could not be asked for an account'):
        _ = server.add_account()


def test_stalwart_run_without_docker_errors_instead_of_skipping(tmp_path: Path) -> None:
    test = 'tests/test_caldav_server.py::test_password_is_left_out_of_the_repr'

    run = subprocess.run(
        [sys.executable, '-m', 'pytest', '-p', 'no:cacheprovider', test, '--caldav-server=stalwart'],
        cwd=Path(__file__).parents[1],
        env={**os.environ, 'PATH': str(tmp_path)},
        capture_output=True,
        text=True,
    )

    assert run.returncode != 0, run.stdout
    assert 'CalDavServerError: Stalwart needs Docker' in run.stdout
    summary = run.stdout.splitlines()[-1]
    assert '1 error' in summary
    assert 'passed' not in summary
    assert 'skipped' not in summary


def test_stopped_server_is_gone(tmp_path: Path) -> None:
    with radicale_server(tmp_path) as server:
        assert server.process.poll() is None

    assert server.process.poll() is not None
    port = urlsplit(server.url).port
    assert port is not None
    with pytest.raises(ConnectionRefusedError):
        socket.create_connection(('127.0.0.1', port), timeout=5).close()
