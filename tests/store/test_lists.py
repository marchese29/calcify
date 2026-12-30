"""Finding the account's task lists."""

import asyncio
import traceback
from collections.abc import Iterator
from dataclasses import replace
from urllib.parse import quote, urljoin
from zoneinfo import ZoneInfo

import httpx2
import pytest

import calcify.store.client
from calcify.model.config import CalDavConfig
from calcify.model.ports import StoreError
from calcify.model.tasks import TaskList
from calcify.store import open_store
from tests.store.stand_in import Reply, multistatus, response, stand_in
from tests.support.caldav import CalDavAccount, CalDavServerError
from tests.support.caldav_client import NAMESPACES, calendar_home, dav_client, make_calendar
from tests.support.process import free_port

TIMEZONE = ZoneInfo('America/Los_Angeles')
PASSWORD = 'not-to-be-repeated'


def _config(url: str, exclude: tuple[str, ...] = ()) -> CalDavConfig:
    return CalDavConfig(url, 'household', PASSWORD, exclude)


def _account_config(account: CalDavAccount, exclude: tuple[str, ...] = ()) -> CalDavConfig:
    return CalDavConfig(account.url, account.username, account.password, exclude)


def _lists(config: CalDavConfig) -> list[TaskList]:
    async def run() -> list[TaskList]:
        async with open_store(config, TIMEZONE) as store:
            return sorted(await store.lists(), key=lambda task_list: task_list.id)

    return asyncio.run(run())


def _error(config: CalDavConfig) -> str:
    with pytest.raises(StoreError) as raised:
        _ = _lists(config)
    message = str(raised.value)
    assert config.password not in message
    return message


@pytest.fixture
def client(caldav_server: CalDavAccount) -> Iterator[httpx2.Client]:
    with dav_client(caldav_server) as client:
        yield client


def _make_mixed_calendar(client: httpx2.Client, segment: str, name: str):
    """A calendar that takes both tasks and events."""
    body = f"""<c:mkcalendar {NAMESPACES}><d:set><d:prop><d:displayname>{name}</d:displayname>
        <c:supported-calendar-component-set><c:comp name="VTODO"/><c:comp name="VEVENT"/>
        </c:supported-calendar-component-set>
    </d:prop></d:set></c:mkcalendar>"""
    made = client.request('MKCALENDAR', urljoin(calendar_home(client), f'{segment}/'), content=body)
    if made.status_code != 201:
        raise CalDavServerError(f'MKCALENDAR {made.request.url} gave {made.status_code}:\n{made.text}')


def test_gives_the_calendars_that_hold_tasks(caldav_server: CalDavAccount, client: httpx2.Client):
    _ = make_calendar(client, 'chores', name='Chores')
    _ = make_calendar(client, 'errands', name='Errands')
    _make_mixed_calendar(client, 'mixed', name='Both')
    _ = make_calendar(client, 'events', component='VEVENT', name='Events')

    assert _lists(_account_config(caldav_server)) == [
        TaskList('chores', 'Chores'),
        TaskList('errands', 'Errands'),
        TaskList('mixed', 'Both'),
    ]


def test_account_with_nothing_has_no_lists(caldav_server: CalDavAccount):
    assert _lists(_account_config(caldav_server)) == []


@pytest.mark.parametrize(
    ('segment', 'list_id'),
    [(quote('my 100% @homé'), 'my 100% @homé'), ('li%2540st', 'li%40st')],
)
def test_id_is_the_decoded_url_segment(caldav_server: CalDavAccount, client: httpx2.Client, segment: str, list_id: str):
    _ = make_calendar(client, segment, name='Odd')

    assert _lists(_account_config(caldav_server)) == [TaskList(list_id, 'Odd')]
    assert _lists(_account_config(caldav_server, exclude=(list_id,))) == []


def test_excluded_list_is_left_out_and_an_unknown_entry_is_warned_about(
    caldav_server: CalDavAccount, client: httpx2.Client, caplog: pytest.LogCaptureFixture
):
    _ = make_calendar(client, 'chores', name='Chores')
    _ = make_calendar(client, 'errands', name='Errands')

    found = _lists(_account_config(caldav_server, exclude=('errands', 'erands')))

    assert found == [TaskList('chores', 'Chores')]
    [warning] = [record for record in caplog.records if record.name.startswith('calcify.')]
    assert warning.levelname == 'WARNING'
    assert "'erands'" in warning.getMessage()


CALENDAR = '<d:resourcetype><d:collection/><c:calendar/></d:resourcetype>'


def _discovery() -> dict[str, Reply | None]:
    """The three discovery answers, for an account with one list."""
    principal = '<d:current-user-principal><d:href>/principal/</d:href></d:current-user-principal>'
    home = '<c:calendar-home-set><d:href>/home/</d:href></c:calendar-home-set>'
    return {
        '/': multistatus(response('/', principal)),
        '/principal/': multistatus(response('/principal/', home)),
        '/home/': multistatus(response('/home/chores/', CALENDAR)),
    }


def test_list_without_a_component_set_or_a_name_is_a_task_list_named_by_its_id():
    with stand_in(_discovery()) as server:
        assert _lists(_config(server.url)) == [TaskList('chores', 'chores')]


BROKEN = {
    'status 500': Reply(500, 'broken', 'text/plain'),
    'malformed XML': Reply(207, '<d:multistatus xmlns:d="DAV:"><d:response>'),
    'HTML page': Reply(200, '<html><body>Sign in</body></html>', 'text/html'),
    'page with status 207': Reply(207, '<html><body>Sign in</body></html>', 'text/html'),
}


@pytest.mark.parametrize('broken', BROKEN.values(), ids=BROKEN.keys())
@pytest.mark.parametrize('path', ['/', '/principal/', '/home/'])
def test_unusable_discovery_answer_is_a_store_error(path: str, broken: Reply):
    with stand_in(_discovery() | {path: broken}) as server:
        _ = _error(_config(server.url))


@pytest.mark.parametrize(('path', 'missing'), [('/', 'current-user-principal'), ('/principal/', 'calendar-home-set')])
def test_answer_without_the_next_url_is_a_store_error(path: str, missing: str):
    with stand_in(_discovery() | {path: multistatus(response(path, '<d:resourcetype/>'))}) as server:
        assert missing in _error(_config(server.url))


def test_relative_href_is_joined_to_the_url_that_answered_after_a_redirect():
    principal = '<d:current-user-principal><d:href>principal/</d:href></d:current-user-principal>'
    home = '<c:calendar-home-set><d:href>/home/</d:href></c:calendar-home-set>'
    replies = {
        '/': Reply(307, '', location='/dav/'),
        '/dav/': multistatus(response('/dav/', principal)),
        '/dav/principal/': multistatus(response('/dav/principal/', home)),
        '/home/': _discovery()['/home/'],
    }

    with stand_in(replies) as server:
        assert _lists(_config(server.url)) == [TaskList('chores', 'chores')]


UNPARSABLE = 'http://[bad/'


@pytest.mark.parametrize(
    ('path', 'reply'),
    [
        (
            '/',
            multistatus(
                response('/', f'<d:current-user-principal><d:href>{UNPARSABLE}</d:href></d:current-user-principal>')
            ),
        ),
        (
            '/principal/',
            multistatus(
                response('/principal/', f'<c:calendar-home-set><d:href>{UNPARSABLE}</d:href></c:calendar-home-set>')
            ),
        ),
        ('/home/', multistatus(response(UNPARSABLE, CALENDAR))),
    ],
)
def test_answer_with_an_unparsable_href_is_a_store_error(path: str, reply: Reply):
    with stand_in(_discovery() | {path: reply}) as server:
        _ = _error(_config(server.url))


def test_wrong_password_is_a_store_error(caldav_server: CalDavAccount):
    _ = _error(replace(_account_config(caldav_server), password=PASSWORD))


def test_password_in_the_url_is_in_no_traceback():
    with stand_in(_discovery() | {'/': Reply(403, 'no', 'text/plain')}) as server:
        config = _config(f'http://household:{PASSWORD}@127.0.0.1:{server.server_port}/')
        with pytest.raises(StoreError) as raised:
            _ = _lists(config)

    assert PASSWORD not in ''.join(traceback.format_exception(raised.value))


def test_server_that_is_not_listening_is_a_store_error():
    _ = _error(_config(f'http://127.0.0.1:{free_port()}/'))


def test_server_that_never_answers_is_a_store_error(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(calcify.store.client, 'REQUEST_TIMEOUT', 1)

    with stand_in({'/': None}) as server:

        async def run():
            async with open_store(_config(server.url), TIMEZONE) as store:
                # A lost request timeout fails here by name instead of hanging the run.
                async with asyncio.timeout(10):
                    with pytest.raises(StoreError):
                        _ = await store.lists()

        asyncio.run(run())


def test_request_timeout_is_30_seconds():
    assert calcify.store.client.REQUEST_TIMEOUT == 30


def test_entering_sends_nothing():
    async def run():
        async with open_store(_config(f'http://127.0.0.1:{free_port()}/'), TIMEZONE):
            pass

    asyncio.run(run())


def test_exit_closes_the_connections():
    with stand_in(_discovery()) as server:

        async def run():
            async with open_store(_config(server.url), TIMEZONE) as store:
                _ = await store.lists()
                assert server.open_connections > 0
            assert await asyncio.to_thread(server.wait_until_closed)

        asyncio.run(run())


def test_lists_works_again_once_the_server_is_back():
    with stand_in(_discovery()) as server:

        async def run():
            async with open_store(_config(server.url), TIMEZONE) as store:
                working, server.replies['/'] = server.replies['/'], BROKEN['status 500']
                with pytest.raises(StoreError):
                    _ = await store.lists()
                server.replies['/'] = working
                assert await store.lists() == (TaskList('chores', 'chores'),)

        asyncio.run(run())
