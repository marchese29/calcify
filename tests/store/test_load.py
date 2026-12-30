"""Loading every task in a list."""

import asyncio
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from urllib.parse import quote
from xml.etree import ElementTree

import httpx2
import pytest

from calcify.model.config import CalDavConfig
from calcify.model.ports import FullSync, StoreError
from calcify.model.tasks import ListId, Task, TaskStatus
from calcify.store import open_store
from tests.store.account import TIMEZONE, account_config, make_mixed_calendar
from tests.store.stand_in import DROPPED, Replies, Reply, discovery, multistatus, response, stand_in
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import CALDAV, DAV, etag, make_calendar, put_object


def _load(config: CalDavConfig, list_id: ListId = 'chores') -> FullSync:
    async def run() -> FullSync:
        async with open_store(config, TIMEZONE) as store:
            return await store.load(list_id)

    return asyncio.run(run())


def _summaries(result: FullSync) -> list[str]:
    return sorted(task.summary for task in result.tasks)


def _warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if record.name.startswith('calcify.') and record.levelno >= logging.WARNING
    ]


def _vtodo(uid: str, *lines: str) -> list[str]:
    return ['BEGIN:VTODO', f'UID:{uid}', 'DTSTAMP:20261201T000000Z', *lines, 'END:VTODO']


def _put_task(client: httpx2.Client, url: str, uid: str, *lines: str) -> None:
    """Store a task whose summary is its UID, unless `lines` give another."""
    summary = [] if any(line.startswith('SUMMARY') for line in lines) else [f'SUMMARY:{uid}']
    put_object(client, url, _vtodo(uid, *summary, *lines))


def test_gives_every_task_in_the_list_with_its_fields_and_etag(caldav_server: CalDavAccount, client: httpx2.Client):
    chores = make_calendar(client, 'chores')
    errands = make_calendar(client, 'errands')
    _put_task(
        client,
        f'{chores}open.ics',
        'open',
        'DESCRIPTION:Front room first',
        'DUE:20261205T090000',
        'PRIORITY:5',
        'X-CALCIFY-TEMPLATE:water-plants',
        'X-CALCIFY-PREV:earlier',
        'X-CALCIFY-ASSIGNEE:dan',
    )
    _put_task(client, f'{chores}done.ics', 'done', 'STATUS:COMPLETED', 'COMPLETED:20261201T120000Z')
    _put_task(client, f'{chores}skipped.ics', 'skipped', 'STATUS:CANCELLED', 'DUE;VALUE=DATE:20261202')
    _put_task(client, f'{errands}elsewhere.ics', 'elsewhere')

    result = _load(account_config(caldav_server))

    def tag(name: str) -> str:
        return etag(client, f'{chores}{name}.ics')

    assert {task.uid: task for task in result.tasks} == {
        'open': Task(
            'chores',
            'open',
            tag('open'),
            'open',
            description='Front room first',
            due=datetime(2026, 12, 5, 9, tzinfo=TIMEZONE),
            priority=5,
            template_id='water-plants',
            prev_uid='earlier',
            assignee='dan',
        ),
        'done': Task(
            'chores',
            'done',
            tag('done'),
            'done',
            status=TaskStatus.COMPLETED,
            completed=datetime(2026, 12, 1, 12, tzinfo=UTC),
        ),
        'skipped': Task(
            'chores', 'skipped', tag('skipped'), 'skipped', due=date(2026, 12, 2), status=TaskStatus.CANCELLED
        ),
    }


def test_empty_list_is_an_empty_full_sync_with_a_new_token_each_time(
    caldav_server: CalDavAccount, client: httpx2.Client
):
    _ = make_calendar(client, 'chores')

    first = _load(account_config(caldav_server))
    second = _load(account_config(caldav_server))

    assert (first.tasks, second.tasks) == ((), ())
    assert first.token and second.token
    assert first.token != second.token


def test_loads_tasks_under_file_names_that_need_encoding(caldav_server: CalDavAccount, client: httpx2.Client):
    chores = make_calendar(client, 'chores')
    names = ['a%20b', '100%25', 'a&b', 'a@b', '%C3%A9']
    for number, name in enumerate(names):
        _put_task(client, f'{chores}{name}.ics', f'task-{number}')

    assert _summaries(_load(account_config(caldav_server))) == [f'task-{number}' for number in range(len(names))]


@pytest.mark.parametrize(
    ('segment', 'list_id'),
    [(quote('my 100% @homé'), 'my 100% @homé'), ('li%2540st', 'li%40st')],
)
def test_loads_from_a_list_whose_url_needs_encoding(
    caldav_server: CalDavAccount, client: httpx2.Client, segment: str, list_id: str
):
    url = make_calendar(client, segment)
    _put_task(client, f'{url}one.ics', 'one')

    assert _summaries(_load(account_config(caldav_server), list_id)) == ['one']


def test_a_percent_encoded_name_is_not_taken_for_the_name_it_spells(
    caldav_server: CalDavAccount, client: httpx2.Client
):
    chores = make_calendar(client, 'chores')
    _put_task(client, f'{chores}bob%2540home.ics', 'percent')

    assert _summaries(_load(account_config(caldav_server))) == ['percent']

    _put_task(client, f'{chores}bob@home.ics', 'at')

    assert _summaries(_load(account_config(caldav_server))) == ['at', 'percent']


def test_loads_a_list_of_150_tasks(caldav_server: CalDavAccount, client: httpx2.Client):
    chores = make_calendar(client, 'chores')
    for number in range(150):
        _put_task(client, f'{chores}{number}.ics', f'{number:03}')

    assert _summaries(_load(account_config(caldav_server))) == [f'{number:03}' for number in range(150)]


def test_unreadable_task_is_left_out_with_a_warning(
    caldav_server: CalDavAccount, client: httpx2.Client, caplog: pytest.LogCaptureFixture
):
    chores = make_calendar(client, 'chores')
    _put_task(client, f'{chores}good.ics', 'good')
    _put_task(client, f'{chores}bad.ics', 'bad', 'PRIORITY:high')

    assert _summaries(_load(account_config(caldav_server))) == ['good']
    [warning] = _warnings(caplog)
    assert "'chores'" in warning
    assert 'bad.ics' in warning


def test_event_is_left_out_without_a_warning(
    caldav_server: CalDavAccount, client: httpx2.Client, caplog: pytest.LogCaptureFixture
):
    mixed = make_mixed_calendar(client, 'mixed', name='Both')
    _put_task(client, f'{mixed}task.ics', 'task')
    put_object(
        client,
        f'{mixed}event.ics',
        ['BEGIN:VEVENT', 'UID:event', 'DTSTAMP:20261201T000000Z', 'DTSTART:20261201T090000Z', 'END:VEVENT'],
    )

    assert _summaries(_load(account_config(caldav_server), 'mixed')) == ['task']
    assert _warnings(caplog) == []


def test_tasks_with_text_that_xml_does_not_allow_are_left_out(
    caldav_server: CalDavAccount, client: httpx2.Client, caplog: pytest.LogCaptureFixture
):
    chores = make_calendar(client, 'chores')
    for name in ['a', 'b', 'c']:
        _put_task(client, f'{chores}{name}.ics', name)
    for name in ['bad-1', 'bad-2']:
        _put_task(client, f'{chores}{name}.ics', name, 'SUMMARY:\uffff')

    assert _summaries(_load(account_config(caldav_server))) == ['a', 'b', 'c']
    first, second = sorted(_warnings(caplog))
    assert "'chores'" in first and 'bad-1.ics' in first
    assert "'chores'" in second and 'bad-2.ics' in second


def test_list_with_only_a_garbling_task_is_empty(caldav_server: CalDavAccount, client: httpx2.Client):
    chores = make_calendar(client, 'chores')
    _put_task(client, f'{chores}bad.ics', 'bad', 'SUMMARY:\uffff')

    assert _load(account_config(caldav_server)).tasks == ()


@pytest.mark.parametrize('list_id', ['nowhere', 'excluded', 'events'])
def test_list_that_the_store_does_not_manage_is_a_store_error(
    caldav_server: CalDavAccount, client: httpx2.Client, list_id: str
):
    _ = make_calendar(client, 'excluded')
    _ = make_calendar(client, 'events', component='VEVENT')

    with pytest.raises(StoreError, match=list_id):
        _ = _load(account_config(caldav_server, exclude=('excluded',)), list_id)


# The rest is scripted: answers that a real server won't give on request.

LIST = '/home/chores/'


def _href(name: str) -> str:
    return f'{LIST}{name}.ics'


def _gone(href: str) -> str:
    return f'<d:response><d:href>{href}</d:href><d:status>HTTP/1.1 404 Not Found</d:status></d:response>'


def _page(
    *hrefs: str,
    token: str | None = 'token-1',
    deleted: tuple[str, ...] = (),
    truncated: bool = False,
    marker: str = LIST,
) -> Reply:
    """One page of a sync report. A truncated one has its marker at the href `marker`."""
    responses = [response(href, '<d:getetag>"1"</d:getetag>') for href in hrefs]
    responses += [_gone(href) for href in deleted]
    if truncated:
        responses.append(
            f'<d:response><d:href>{marker}</d:href><d:status>HTTP/1.1 507 Insufficient Storage</d:status></d:response>'
        )
    if token is not None:
        responses.append(f'<d:sync-token>{token}</d:sync-token>')
    return multistatus(*responses)


@dataclass(frozen=True)
class _Multiget:
    hrefs: list[str]
    wants_text: bool

    def stored(self, href: str) -> str:
        """The answer for an object that is there, with its href as its UID and summary."""
        ics = '\n'.join(['BEGIN:VCALENDAR', *_vtodo(href, f'SUMMARY:{href}'), 'END:VCALENDAR'])
        text = f'<c:calendar-data>{ics}</c:calendar-data>' if self.wants_text else ''
        return response(href, f'<d:getetag>"1"</d:getetag>{text}')

    def all_stored(self) -> Reply:
        return multistatus(*(self.stored(href) for href in self.hrefs))


@dataclass
class _ChoresList:
    """The list `chores` on a stand-in, which keeps what it was asked."""

    pages: Mapping[str, Reply]
    """The sync report's page for each token."""
    multiget: Callable[[_Multiget], Reply] = _Multiget.all_stored
    tokens: list[str] = field(default_factory=list[str])
    multigets: list[_Multiget] = field(default_factory=list[_Multiget])

    def __call__(self, body: str) -> Reply:
        if not body:  # python-caldav's probe after a dropped connection
            return Reply(405, '', 'text/plain')
        request = ElementTree.fromstring(body)
        if request.tag == f'{DAV}sync-collection':
            token = request.findtext(f'{DAV}sync-token') or ''
            self.tokens.append(token)
            return self.pages[token]
        hrefs = [element.text or '' for element in request.findall(f'{DAV}href')]
        multiget = _Multiget(hrefs, request.find(f'{DAV}prop/{CALDAV}calendar-data') is not None)
        self.multigets.append(multiget)
        return self.multiget(multiget)


def _load_from(chores: _ChoresList) -> FullSync:
    replies: Replies = discovery() | {LIST: chores}
    with stand_in(replies) as server:
        return _load(CalDavConfig(server.url, 'household', 'password', ()))


def test_follows_a_truncated_report_and_the_later_page_is_right():
    chores = _ChoresList(
        {
            '': _page(_href('a'), _href('b'), token='token-1', truncated=True),
            'token-1': _page(_href('c'), token='token-2', deleted=(_href('b'),)),
        }
    )

    assert _summaries(_load_from(chores)) == [_href('a'), _href('c')]
    assert chores.tokens == ['', 'token-1']
    assert [multiget.hrefs for multiget in chores.multigets] == [[_href('a'), _href('c')]]


def test_truncation_marker_is_no_object_whatever_its_href():
    chores = _ChoresList(
        {
            '': _page(_href('a'), token='token-1', truncated=True, marker=f'{LIST}marker'),
            'token-1': _page(_href('b'), token='token-2'),
        }
    )

    assert _summaries(_load_from(chores)) == [_href('a'), _href('b')]
    assert [multiget.hrefs for multiget in chores.multigets] == [[_href('a'), _href('b')]]


def test_asks_for_an_object_by_the_href_the_server_wrote():
    chores = _ChoresList({'': _page(_href('sl%2Fash'))})

    assert _summaries(_load_from(chores)) == [_href('sl%2Fash')]
    assert [multiget.hrefs for multiget in chores.multigets] == [[_href('sl%2Fash')]]


def test_report_that_names_the_list_and_answers_spelled_differently():
    def respelled(multiget: _Multiget) -> Reply:
        return multistatus(*(multiget.stored(href.replace('%40', '@')) for href in multiget.hrefs))

    chores = _ChoresList({'': _page(LIST, _href('a%40b'))}, respelled)

    assert _summaries(_load_from(chores)) == [_href('a@b')]
    assert [multiget.hrefs for multiget in chores.multigets] == [[_href('a%40b')]]


def test_object_deleted_before_the_multiget_is_left_out(caplog: pytest.LogCaptureFixture):
    def b_is_gone(multiget: _Multiget) -> Reply:
        return multistatus(multiget.stored(_href('a')), _gone(_href('b')))

    chores = _ChoresList({'': _page(_href('a'), _href('b'))}, b_is_gone)

    assert _summaries(_load_from(chores)) == [_href('a')]
    assert _warnings(caplog) == []


def test_asks_for_at_most_100_objects_at_a_time():
    hrefs = [_href(str(number)) for number in range(150)]
    chores = _ChoresList({'': _page(*hrefs)})

    assert len(_load_from(chores).tasks) == 150
    assert [len(multiget.hrefs) for multiget in chores.multigets] == [100, 50]


UNUSABLE_REPORTS = {
    'truncated without a token': {'': _page(_href('a'), token=None, truncated=True)},
    'truncated with the same token': {
        '': _page(_href('a'), truncated=True),
        'token-1': _page(_href('b'), truncated=True),
    },
    'no token': {'': _page(_href('a'), token=None)},
    'HTML page': {'': Reply(200, '<html><body>Sign in</body></html>', 'text/html')},
    'malformed XML': {'': Reply(207, '<d:multistatus xmlns:d="DAV:"><d:response>')},
}


@pytest.mark.parametrize('pages', UNUSABLE_REPORTS.values(), ids=UNUSABLE_REPORTS.keys())
def test_unusable_report_is_a_store_error(pages: dict[str, Reply]):
    chores = _ChoresList(pages)

    with pytest.raises(StoreError):
        _ = _load_from(chores)

    assert chores.multigets == []


def _answer_for_a(props: str, status: str = '') -> Reply:
    propstat = f'<d:propstat><d:prop>{props}</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat>'
    return multistatus(f'<d:response><d:href>{_href("a")}</d:href>{status}{propstat}</d:response>')


ETAG = '<d:getetag>"1"</d:getetag>'
TEXT = '<c:calendar-data>BEGIN:VCALENDAR</c:calendar-data>'
UNUSABLE_MULTIGETS = {
    'href left out': multistatus(),
    'no ETag': _answer_for_a(TEXT),
    'no text': _answer_for_a(ETAG),
    'failing status': _answer_for_a(ETAG + TEXT, '<d:status>HTTP/1.1 403 Forbidden</d:status>'),
    'HTML page': Reply(200, '<html><body>Sign in</body></html>', 'text/html'),
    'dropped connection': DROPPED,
}


@pytest.mark.parametrize('reply', UNUSABLE_MULTIGETS.values(), ids=UNUSABLE_MULTIGETS.keys())
def test_unusable_multiget_answer_is_a_store_error(reply: Reply):
    chores = _ChoresList({'': _page(_href('a'))}, lambda _: reply)

    with pytest.raises(StoreError):
        _ = _load_from(chores)


def test_error_on_the_second_multiget_is_a_store_error():
    def second_fails(multiget: _Multiget) -> Reply:
        return multiget.all_stored() if len(multiget.hrefs) == 100 else Reply(500, 'broken', 'text/plain')

    chores = _ChoresList({'': _page(*(_href(str(number)) for number in range(101)))}, second_fails)

    with pytest.raises(StoreError):
        _ = _load_from(chores)

    assert len(chores.multigets) == 2


def test_no_further_multiget_after_one_answers_500():
    chores = _ChoresList(
        {'': _page(*(_href(str(number)) for number in range(101)))}, lambda _: Reply(500, 'broken', 'text/plain')
    )

    with pytest.raises(StoreError):
        _ = _load_from(chores)

    assert len(chores.multigets) == 1


GARBLED = Reply(207, '<d:multistatus xmlns:d="DAV:"><d:response>')


# A batch of 100 is halved six times down to one href, and then comes the check.
@pytest.mark.parametrize(('count', 'requests'), [(1, 2), (5, 4), (100, 8)])
def test_server_that_garbles_every_multiget_is_a_store_error(count: int, requests: int):
    chores = _ChoresList({'': _page(*(_href(str(number)) for number in range(count)))}, lambda _: GARBLED)

    with pytest.raises(StoreError):
        _ = _load_from(chores)

    assert len(chores.multigets) == requests
    assert not chores.multigets[-1].wants_text


def test_object_deleted_before_the_check_is_left_out_without_a_warning(caplog: pytest.LogCaptureFixture):
    def garbled_then_gone(multiget: _Multiget) -> Reply:
        return GARBLED if multiget.wants_text else multistatus(_gone(_href('a')))

    chores = _ChoresList({'': _page(_href('a'))}, garbled_then_gone)

    assert _load_from(chores).tasks == ()
    assert _warnings(caplog) == []
