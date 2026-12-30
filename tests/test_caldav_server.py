"""The test CalDAV server, driven over plain HTTP as another client would."""

import os
import socket
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

import httpx2
import pytest

from tests.support.caldav import CalDavAccount, CalDavServerError
from tests.support.process import free_port
from tests.support.radicale import radicale_process, radicale_server
from tests.support.stalwart import StalwartServer, stalwart_server

DAV = '{DAV:}'
CALDAV = '{urn:ietf:params:xml:ns:caldav}'
NAMESPACES = 'xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"'


@pytest.fixture
def client(caldav_server: CalDavAccount) -> Iterator[httpx2.Client]:
    with _client(caldav_server) as client:
        yield client


def _client(account: CalDavAccount) -> httpx2.Client:
    return httpx2.Client(base_url=account.url, auth=(account.username, account.password), trust_env=False)


def _multistatus(response: httpx2.Response) -> ElementTree.Element:
    assert response.status_code == 207, response.text
    return ElementTree.fromstring(response.content)


def _propfind(client: httpx2.Client, url: str, prop: str, depth: int = 0) -> ElementTree.Element:
    body = f'<d:propfind {NAMESPACES}><d:prop>{prop}</d:prop></d:propfind>'
    return _multistatus(client.request('PROPFIND', url, content=body, headers={'Depth': str(depth)}))


def _href(element: ElementTree.Element, path: str) -> str:
    href = element.findtext(f'.//{path}/{DAV}href')
    assert href, ElementTree.tostring(element)
    return href


def _calendar_home(client: httpx2.Client) -> str:
    """Discovery from the account's URL: the principal, then its calendar home."""
    start = str(client.base_url)
    found = _propfind(client, start, '<d:current-user-principal/>')
    principal = urljoin(start, _href(found, f'{DAV}current-user-principal'))
    found = _propfind(client, principal, '<c:calendar-home-set/>')
    return urljoin(principal, _href(found, f'{CALDAV}calendar-home-set'))


def _calendars(client: httpx2.Client, home: str) -> list[str]:
    found = _propfind(client, home, '<d:resourcetype/>', depth=1)
    return [
        response.findtext(f'{DAV}href', '')
        for response in found.iter(f'{DAV}response')
        if response.find(f'.//{DAV}resourcetype/{CALDAV}calendar') is not None
    ]


def _make_task_list(client: httpx2.Client, name: str) -> str:
    url = urljoin(_calendar_home(client), f'{name}/')
    body = f"""<c:mkcalendar {NAMESPACES}><d:set><d:prop>
        <c:supported-calendar-component-set><c:comp name="VTODO"/></c:supported-calendar-component-set>
    </d:prop></d:set></c:mkcalendar>"""
    response = client.request('MKCALENDAR', url, content=body)
    assert response.status_code == 201, response.text
    return url


def _put_task(client: httpx2.Client, url: str, uid: str, summary: str) -> None:
    lines = [
        'BEGIN:VCALENDAR',
        'VERSION:2.0',
        'PRODID:-//calcify//tests//EN',
        'BEGIN:VTODO',
        f'UID:{uid}',
        'DTSTAMP:20261229T000000Z',
        f'SUMMARY:{summary}',
        'X-CALCIFY-TEMPLATE:template-1',
        'END:VTODO',
        'END:VCALENDAR',
        '',
    ]
    response = client.put(url, content='\r\n'.join(lines), headers={'Content-Type': 'text/calendar'})
    assert response.status_code == 201, response.text


def _sync(client: httpx2.Client, task_list: str, token: str) -> tuple[list[str], str]:
    """The paths a `sync-collection` report names since `token`, and the next token."""
    body = f"""<d:sync-collection {NAMESPACES}>
        <d:sync-token>{token}</d:sync-token><d:sync-level>1</d:sync-level><d:prop><d:getetag/></d:prop>
    </d:sync-collection>"""
    report = _multistatus(client.request('REPORT', task_list, content=body))
    hrefs = [response.findtext(f'{DAV}href', '') for response in report.findall(f'{DAV}response')]
    return hrefs, report.findtext(f'{DAV}sync-token', '')


def test_discovery_finds_an_empty_calendar_home(client: httpx2.Client) -> None:
    assert _calendars(client, _calendar_home(client)) == []


def test_task_round_trips_with_its_custom_property(client: httpx2.Client) -> None:
    task_list = _make_task_list(client, 'chores')
    url = urljoin(task_list, 'file-name.ics')
    _put_task(client, url, uid='a-different-uid', summary='Water plants')

    response = client.get(url)

    assert response.status_code == 200
    assert response.headers['ETag']
    lines = response.text.splitlines()
    assert 'UID:a-different-uid' in lines
    assert 'X-CALCIFY-TEMPLATE:template-1' in lines
    components = _propfind(client, task_list, '<c:supported-calendar-component-set/>')
    assert [component.get('name') for component in components.iter(f'{CALDAV}comp')] == ['VTODO']


def test_sync_names_what_changed_since_the_token(client: httpx2.Client) -> None:
    task_list = _make_task_list(client, 'chores')
    edited, deleted, untouched = (urljoin(task_list, f'{name}.ics') for name in ('edited', 'deleted', 'untouched'))
    for url in (edited, deleted, untouched):
        _put_task(client, url, uid=url.rsplit('/', 1)[-1], summary='Before')
    _, token = _sync(client, task_list, token='')

    response = client.put(edited, content=client.get(edited).text.replace('Before', 'After'))
    assert response.is_success, response.text
    assert client.delete(deleted).is_success

    changed, _ = _sync(client, task_list, token)

    assert sorted(changed) == sorted(urlsplit(url).path for url in (edited, deleted))


@pytest.mark.parametrize('password', [None, 'wrong'])
def test_bad_credentials_are_refused(caldav_server: CalDavAccount, password: str | None) -> None:
    auth = None if password is None else (caldav_server.username, password)

    response = httpx2.request('PROPFIND', caldav_server.url, auth=auth, trust_env=False)

    assert response.status_code == 401


def test_accounts_are_separate(new_caldav_account: Callable[[], CalDavAccount]) -> None:
    first, second = new_caldav_account(), new_caldav_account()
    assert first.username != second.username
    with _client(first) as first_client, _client(second) as second_client:
        task_list = _make_task_list(first_client, 'chores')
        first_home = _calendar_home(first_client)
        second_home = _calendar_home(second_client)

        assert _calendars(first_client, first_home) == [urlsplit(task_list).path]
        assert second_home != first_home
        assert _calendars(second_client, second_home) == []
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
    _stand_in_docker(tmp_path, "#!/bin/sh\necho 'domainId: required' >&2\nexit 1\n")
    monkeypatch.setenv('PATH', str(tmp_path))
    server = StalwartServer('http://127.0.0.1/dav/cal/', 'container', 'domain', 'password')

    with pytest.raises(CalDavServerError, match='Stalwart refused `create Account/User`:\ndomainId: required'):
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
