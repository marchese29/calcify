"""Syncing only what changed in a list."""

import asyncio
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

import httpx2
import pytest

from calcify.model.config import CalDavConfig
from calcify.model.ports import DeltaSync, FullSync, StoreError, SyncToken, TaskStore
from calcify.model.tasks import ListId
from calcify.store import open_store
from tests.support.account import (
    TIMEZONE,
    UNREADABLE,
    account_config,
    make_mixed_calendar,
    put_event,
    put_task,
    warnings,
)
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import DAV, delete_object, etag, make_calendar
from tests.support.stand_in import Proxy, Reply, Request, multistatus, response, serving


@dataclass(frozen=True)
class _Store:
    """One store, kept open between a test's calls."""

    runner: asyncio.Runner
    store: TaskStore

    def load(self, list_id: ListId = 'chores') -> FullSync:
        return self.runner.run(self.store.load(list_id))

    def sync(self, token: SyncToken, list_id: ListId = 'chores') -> FullSync | DeltaSync:
        return self.runner.run(self.store.sync(list_id, token))

    def delta(self, token: SyncToken, list_id: ListId = 'chores') -> DeltaSync:
        result = self.sync(token, list_id)
        assert isinstance(result, DeltaSync)
        return result


@contextmanager
def _open(config: CalDavConfig) -> Generator[_Store]:
    context = open_store(config, TIMEZONE)
    with asyncio.Runner() as runner:
        store = runner.run(context.__aenter__())
        try:
            yield _Store(runner, store)
        finally:
            _ = runner.run(context.__aexit__(None, None, None))


def _upserted(delta: DeltaSync) -> list[str]:
    return sorted(task.uid for task in delta.upserted)


def _is_empty(delta: DeltaSync) -> bool:
    return (delta.upserted, delta.removed) == ((), ())


@pytest.fixture
def chores(client: httpx2.Client) -> str:
    """The URL of the list `chores`."""
    return make_calendar(client, 'chores')


@pytest.fixture
def store(caldav_server: CalDavAccount, chores: str) -> Generator[_Store]:
    with _open(account_config(caldav_server)) as store:
        yield store


def test_sync_without_changes_is_empty(client: httpx2.Client, chores: str, store: _Store):
    put_task(client, f'{chores}a.ics', 'a')

    first = store.delta(store.load().token)
    second = store.delta(first.token)

    assert _is_empty(first) and _is_empty(second)


def test_gives_an_add_an_edit_and_a_delete(client: httpx2.Client, chores: str, store: _Store):
    put_task(client, f'{chores}edited.ics', 'edited')
    put_task(client, f'{chores}some-file.ics', 'deleted')
    put_task(client, f'{chores}untouched.ics', 'untouched')
    token = store.load().token

    put_task(client, f'{chores}added.ics', 'added')
    put_task(client, f'{chores}edited.ics', 'edited', 'SUMMARY:Water the ferns')
    delete_object(client, f'{chores}some-file.ics')
    delta = store.delta(token)

    assert {task.uid: task.etag for task in delta.upserted} == {
        uid: etag(client, f'{chores}{uid}.ics') for uid in ['added', 'edited']
    }
    assert delta.removed == ('deleted',)
    assert _is_empty(store.delta(delta.token))


def test_reports_the_delete_of_a_task_first_seen_by_a_sync(client: httpx2.Client, chores: str, store: _Store):
    token = store.load().token
    put_task(client, f'{chores}file.ics', 'later')
    token = store.delta(token).token

    delete_object(client, f'{chores}file.ics')

    assert store.delta(token).removed == ('later',)


def test_tells_apart_names_that_differ_by_encoding(client: httpx2.Client, chores: str, store: _Store):
    put_task(client, f'{chores}bob%2540home.ics', 'percent')
    put_task(client, f'{chores}bob@home.ics', 'at')
    token = store.load().token

    delete_object(client, f'{chores}bob%2540home.ics')
    first = store.delta(token)
    delete_object(client, f'{chores}bob@home.ics')
    second = store.delta(first.token)

    assert (first.removed, second.removed) == (('percent',), ('at',))


def test_task_moved_to_another_file_name_is_only_upserted(client: httpx2.Client, chores: str, store: _Store):
    put_task(client, f'{chores}old.ics', 'moved')
    token = store.load().token

    delete_object(client, f'{chores}old.ics')
    put_task(client, f'{chores}new.ics', 'moved')
    delta = store.delta(token)

    assert (_upserted(delta), delta.removed) == (['moved'], ())


def test_task_replaced_at_its_url_removes_the_old_uid(client: httpx2.Client, chores: str, store: _Store):
    put_task(client, f'{chores}file.ics', 'old')
    token = store.load().token

    delete_object(client, f'{chores}file.ics')  # Radicale refuses to change the UID of an object that is there
    put_task(client, f'{chores}file.ics', 'new')
    delta = store.delta(token)

    assert (_upserted(delta), delta.removed) == (['new'], ('old',))


def test_task_added_and_deleted_between_syncs_is_not_reported(client: httpx2.Client, chores: str, store: _Store):
    token = store.load().token

    put_task(client, f'{chores}brief.ics', 'brief')
    delete_object(client, f'{chores}brief.ics')

    assert _is_empty(store.delta(token))


@pytest.mark.parametrize('unreadable', [UNREADABLE, ('SUMMARY:\uffff',)], ids=['no due date', 'bad XML'])
def test_task_that_becomes_unreadable_is_removed_until_repaired(
    client: httpx2.Client, chores: str, store: _Store, caplog: pytest.LogCaptureFixture, unreadable: tuple[str, ...]
):
    put_task(client, f'{chores}bad.ics', 'bad')
    put_task(client, f'{chores}other.ics', 'other')
    token = store.load().token

    put_task(client, f'{chores}other.ics', 'other', 'SUMMARY:Changed')
    put_task(client, f'{chores}bad.ics', 'bad', *unreadable)
    broken = store.delta(token)

    assert (_upserted(broken), broken.removed) == (['other'], ('bad',))
    [warning] = warnings(caplog)
    assert 'bad.ics' in warning

    quiet = store.delta(broken.token)
    put_task(client, f'{chores}bad.ics', 'bad')
    repaired = store.delta(quiet.token)

    assert _is_empty(quiet)
    assert (_upserted(repaired), repaired.removed) == (['bad'], ())


def test_events_are_not_reported(caldav_server: CalDavAccount, client: httpx2.Client, caplog: pytest.LogCaptureFixture):
    mixed = make_mixed_calendar(client, 'mixed', name='Both')
    with _open(account_config(caldav_server)) as store:
        token = store.load('mixed').token

        put_event(client, f'{mixed}event.ics', 'event')
        added = store.delta(token, 'mixed')
        put_event(client, f'{mixed}event.ics', 'event', 'SUMMARY:Moved')
        edited = store.delta(added.token, 'mixed')
        delete_object(client, f'{mixed}event.ics')
        deleted = store.delta(edited.token, 'mixed')

    assert _is_empty(added) and _is_empty(edited) and _is_empty(deleted)
    assert warnings(caplog) == []


def _is_full_sync_of(store: _Store, token: SyncToken, *uids: str, list_id: ListId = 'chores'):
    """Check that `token` gets everything in the list, with a token that works."""
    result = store.sync(token, list_id)
    assert isinstance(result, FullSync)
    assert sorted(task.uid for task in result.tasks) == list(uids)
    assert _is_empty(store.delta(result.token, list_id))


def test_token_from_another_store_is_a_full_sync(
    caldav_server: CalDavAccount, client: httpx2.Client, chores: str, store: _Store
):
    put_task(client, f'{chores}a.ics', 'a')
    _ = store.load()
    with _open(account_config(caldav_server)) as other:
        foreign = other.load().token

    _is_full_sync_of(store, foreign, 'a')


def test_token_from_another_empty_list_is_a_full_sync(client: httpx2.Client, store: _Store):
    _ = make_calendar(client, 'errands')
    errands = store.load('errands').token
    _ = store.load()

    _is_full_sync_of(store, errands)


def test_made_up_token_is_a_full_sync(client: httpx2.Client, chores: str, store: _Store):
    put_task(client, f'{chores}a.ics', 'a')

    _is_full_sync_of(store, 'made-up', 'a')


def test_token_older_than_the_latest_is_a_full_sync(client: httpx2.Client, chores: str, store: _Store):
    put_task(client, f'{chores}a.ics', 'a')
    older = store.load().token
    _ = store.delta(older)

    _is_full_sync_of(store, older, 'a')


# The rest is scripted: a proxy that counts the requests, and changes an answer of the real server.


@pytest.fixture
def proxy(caldav_server: CalDavAccount) -> Generator[Proxy]:
    with httpx2.Client(base_url=caldav_server.url, trust_env=False) as upstream, serving(Proxy(upstream)) as proxy:
        yield proxy


@pytest.fixture
def proxied(caldav_server: CalDavAccount, proxy: Proxy, chores: str) -> Generator[_Store]:
    """A store that reaches the test's account through `proxy`."""
    url = urljoin(proxy.url, urlsplit(caldav_server.url).path)
    with _open(CalDavConfig(url, caldav_server.username, caldav_server.password, ())) as store:
        yield store


def _report_kinds(bodies: list[str]) -> list[str]:
    """Each sync report among `bodies`: `full` if it sent no token, else `since`."""
    reports = [ElementTree.fromstring(body) for body in bodies if 'sync-collection' in body]
    return ['since' if report.findtext(f'{DAV}sync-token') else 'full' for report in reports]


def _refusing_the_token(refusal: Reply) -> Callable[[Request], Reply | None]:
    """An intercept that answers every sync report that has a token with `refusal`."""
    return lambda request: refusal if _report_kinds([request.body]) == ['since'] else None


VALID_SYNC_TOKEN = '<d:error xmlns:d="DAV:"><d:valid-sync-token/></d:error>'
REFUSALS = {
    '403 valid-sync-token': Reply(403, VALID_SYNC_TOKEN),
    '507 valid-sync-token': Reply(507, VALID_SYNC_TOKEN),
    'bare 400': Reply(400, 'Bad Request', 'text/plain'),
}


@pytest.mark.parametrize('refusal', REFUSALS.values(), ids=REFUSALS.keys())
def test_refused_server_token_is_a_full_sync(
    client: httpx2.Client, chores: str, proxy: Proxy, proxied: _Store, refusal: Reply
):
    token = proxied.load().token
    put_task(client, f'{chores}a.ics', 'a')
    proxy.intercept = _refusing_the_token(refusal)
    proxy.bodies.clear()

    result = proxied.sync(token)

    assert isinstance(result, FullSync)
    assert [task.uid for task in result.tasks] == ['a']
    assert _report_kinds(proxy.bodies) == ['since', 'full']


@pytest.mark.parametrize('status', [500, 429, 401])
def test_other_failure_of_the_report_is_a_store_error(proxy: Proxy, proxied: _Store, status: int):
    token = proxied.load().token
    proxy.intercept = _refusing_the_token(Reply(status, 'no', 'text/plain'))
    proxy.bodies.clear()

    with pytest.raises(StoreError):
        _ = proxied.sync(token)

    assert _report_kinds(proxy.bodies) == ['since']


def test_failed_sync_changes_nothing(client: httpx2.Client, chores: str, proxy: Proxy, proxied: _Store):
    put_task(client, f'{chores}edited.ics', 'edited')
    put_task(client, f'{chores}deleted.ics', 'deleted')
    token = proxied.load().token
    put_task(client, f'{chores}added.ics', 'added')
    put_task(client, f'{chores}edited.ics', 'edited', 'SUMMARY:Changed')
    delete_object(client, f'{chores}deleted.ics')

    proxy.intercept = lambda request: (
        Reply(500, 'broken', 'text/plain') if 'calendar-multiget' in request.body else None
    )
    with pytest.raises(StoreError):
        _ = proxied.sync(token)
    proxy.intercept = lambda _: None
    delta = proxied.delta(token)

    assert (_upserted(delta), delta.removed) == (['added', 'edited'], ('deleted',))


def test_gathers_deletions_across_the_pages_of_a_report(
    client: httpx2.Client, chores: str, proxy: Proxy, proxied: _Store
):
    put_task(client, f'{chores}a.ics', 'a')
    put_task(client, f'{chores}b.ics', 'b')
    token = proxied.load().token

    path = urlsplit(chores).path
    gone = f'<d:response><d:href>{path}a.ics</d:href><d:status>HTTP/1.1 404 Not Found</d:status></d:response>'
    more = f'<d:response><d:href>{path}</d:href><d:status>HTTP/1.1 507 Insufficient Storage</d:status></d:response>'
    first = multistatus(gone, more, '<d:sync-token>page-2</d:sync-token>')
    changed = response(f'{path}b.ics', '<d:getetag>"1"</d:getetag>')
    second = multistatus(changed, '<d:sync-token>page-3</d:sync-token>')

    def paged(request: Request) -> Reply | None:
        if 'sync-collection' not in request.body:
            return None
        match ElementTree.fromstring(request.body).findtext(f'{DAV}sync-token'):
            case 'page-2':
                return second
            case None | '':
                return None
            case _:
                return first

    proxy.intercept = paged
    proxy.bodies.clear()
    delta = proxied.delta(token)

    assert (_upserted(delta), delta.removed) == (['b'], ('a',))
    assert _report_kinds(proxy.bodies) == ['since', 'since']


def test_sends_only_the_requests_it_needs(client: httpx2.Client, chores: str, proxy: Proxy, proxied: _Store):
    put_task(client, f'{chores}a.ics', 'a')
    put_task(client, f'{chores}b.ics', 'b')
    token = proxied.load().token

    def requests() -> int:
        nonlocal token
        proxy.bodies.clear()
        token = proxied.delta(token).token
        return len(proxy.bodies)

    assert requests() == 1
    put_task(client, f'{chores}a.ics', 'a', 'SUMMARY:Changed')
    assert requests() == 2
    put_task(client, f'{chores}a.ics', 'a', 'SUMMARY:\uffff')
    assert requests() == 3
    assert requests() == 1
