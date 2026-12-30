"""Creating and deleting tasks on the server."""

import asyncio
import re
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from urllib.parse import urljoin, urlsplit

import httpx2
import pytest

from calcify.model.config import CalDavConfig
from calcify.model.duration import CalendarDuration
from calcify.model.ports import Conflict, DeltaSync, FullSync, NotFound, StoreError, SyncToken, UnwritableTask
from calcify.model.tasks import Alarm, ListId, Task, TaskStatus
from calcify.store import open_store
from calcify.store.store import CalDavStore
from tests.support.account import TIMEZONE, account_config, put_task
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import delete_object, etag, make_calendar, objects_by_uid
from tests.support.stand_in import Proxy, serving


@dataclass(frozen=True)
class _Store:
    """One store, kept open between a test's calls."""

    runner: asyncio.Runner
    store: CalDavStore

    def load(self, list_id: ListId = 'chores') -> FullSync:
        return self.runner.run(self.store.load(list_id))

    def delta(self, token: SyncToken, list_id: ListId = 'chores') -> DeltaSync:
        result = self.runner.run(self.store.sync(list_id, token))
        assert isinstance(result, DeltaSync)
        return result

    def create(self, task: Task) -> Task:
        return self.runner.run(self.store.create(task))

    def delete(self, task: Task) -> None:
        self.runner.run(self.store.delete(task))


@contextmanager
def _open(config: CalDavConfig) -> Generator[_Store]:
    context = open_store(config, TIMEZONE)
    with asyncio.Runner() as runner:
        store = runner.run(context.__aenter__())
        try:
            yield _Store(runner, store)
        finally:
            _ = runner.run(context.__aexit__(None, None, None))


@pytest.fixture
def chores(client: httpx2.Client) -> str:
    """The URL of the list `chores`."""
    return make_calendar(client, 'chores')


@pytest.fixture
def store(caldav_server: CalDavAccount, chores: str) -> Generator[_Store]:
    with _open(account_config(caldav_server, exclude=('hidden',))) as store:
        yield store


def _task(uid: str = 'water', summary: str = 'Water plants', list_id: ListId = 'chores') -> Task:
    return Task(list_id, uid, '', summary)


def _is_empty(delta: DeltaSync) -> bool:
    return (delta.upserted, delta.removed) == ((), ())


def test_create_stores_one_object_and_returns_the_task(client: httpx2.Client, chores: str, store: _Store):
    task = Task(
        'chores',
        'every-field',
        '',
        'Water plants',
        description='Front room first,\nthen the hall; slowly',
        due=datetime(2026, 12, 5, 9, tzinfo=TIMEZONE),
        start=datetime(2026, 12, 4, 9, tzinfo=TIMEZONE),
        status=TaskStatus.COMPLETED,
        completed=datetime(2026, 12, 4, 12, tzinfo=UTC),
        priority=5,
        categories=('home', 'plants'),
        alarm=Alarm(CalendarDuration(seconds=int(timedelta(hours=1).total_seconds()))),
        template_id='water-plants',
        prev_uid='earlier',
        assignee='dan',
    )

    created = store.create(task)

    objects = objects_by_uid(client, chores)
    assert list(objects) == ['every-field']
    assert created == replace(task, etag=etag(client, objects['every-field']))


def test_a_sync_and_a_load_give_a_created_task(store: _Store):
    token = store.load().token

    created = store.create(_task())
    delta = store.delta(token)

    assert (delta.upserted, delta.removed) == ((created,), ())
    assert store.load().tasks == (created,)


def test_create_of_a_uid_the_store_created_is_a_conflict(client: httpx2.Client, chores: str, store: _Store):
    created = store.create(_task())

    with pytest.raises(Conflict):
        _ = store.create(_task(summary='Again'))

    assert etag(client, objects_by_uid(client, chores)['water']) == created.etag


def test_the_server_refuses_a_second_create_the_store_knows_nothing_of(
    caldav_server: CalDavAccount, client: httpx2.Client, chores: str, store: _Store
):
    created = store.create(_task())

    with _open(account_config(caldav_server)) as other, pytest.raises(Conflict):
        _ = other.create(_task(summary='Again'))

    assert etag(client, objects_by_uid(client, chores)['water']) == created.etag


def test_create_of_a_loaded_uid_under_another_file_name_is_a_conflict(
    client: httpx2.Client, chores: str, store: _Store
):
    put_task(client, f'{chores}theirs.ics', 'water')
    _ = store.load()

    with pytest.raises(Conflict):
        _ = store.create(_task())

    assert objects_by_uid(client, chores) == {'water': f'{chores}theirs.ics'}


def test_create_of_an_unseen_uid_under_another_file_name_is_a_conflict(
    client: httpx2.Client, chores: str, store: _Store
):
    _ = store.load()
    put_task(client, f'{chores}theirs.ics', 'water')

    with pytest.raises(Conflict):
        _ = store.create(_task())

    assert objects_by_uid(client, chores) == {'water': f'{chores}theirs.ics'}


@pytest.mark.parametrize('given', ['', '"made-up"'])
def test_create_ignores_the_etag_it_is_given(client: httpx2.Client, chores: str, store: _Store, given: str):
    created = store.create(replace(_task(), etag=given))

    assert created == replace(_task(), etag=etag(client, objects_by_uid(client, chores)['water']))


def test_a_uid_that_no_path_could_hold_is_created_synced_and_deleted(client: httpx2.Client, chores: str, store: _Store):
    uid = 'water the/café'
    token = store.load().token

    created = store.create(_task(uid))
    url = objects_by_uid(client, chores)[uid]
    added = store.delta(token)
    store.delete(created)
    deleted = store.delta(added.token)

    assert re.fullmatch(r'[0-9a-f]{64}\.ics', url.rsplit('/', 1)[-1])
    assert added.upserted == (created,)
    assert deleted.removed == (uid,)
    assert objects_by_uid(client, chores) == {}


def test_create_of_an_unwritable_task_stores_nothing(client: httpx2.Client, chores: str, store: _Store):
    with pytest.raises(UnwritableTask):
        _ = store.create(replace(_task(), priority=10))

    assert objects_by_uid(client, chores) == {}


@pytest.mark.parametrize('list_id', ['hidden', 'events', 'missing'])
def test_writes_to_a_list_the_store_does_not_manage_are_not_found(
    client: httpx2.Client, store: _Store, list_id: ListId
):
    hidden = make_calendar(client, 'hidden')
    put_task(client, f'{hidden}there.ics', 'there')
    _ = make_calendar(client, 'events', 'VEVENT')
    tag = etag(client, f'{hidden}there.ics')

    with pytest.raises(NotFound):
        _ = store.create(_task(list_id=list_id))
    with pytest.raises(NotFound):
        store.delete(Task(list_id, 'there', tag, 'there'))

    assert objects_by_uid(client, hidden) == {'there': f'{hidden}there.ics'}
    assert etag(client, f'{hidden}there.ics') == tag


def test_delete_removes_the_object_and_the_next_sync_reports_it_once(client: httpx2.Client, chores: str, store: _Store):
    put_task(client, f'{chores}theirs.ics', 'water')
    loaded = store.load()

    store.delete(loaded.tasks[0])
    delta = store.delta(loaded.token)

    assert objects_by_uid(client, chores) == {}
    assert (delta.upserted, delta.removed) == ((), ('water',))
    assert _is_empty(store.delta(delta.token))


def test_delete_of_a_task_another_client_changed_is_a_conflict(client: httpx2.Client, chores: str, store: _Store):
    put_task(client, f'{chores}theirs.ics', 'water')
    [task] = store.load().tasks
    put_task(client, f'{chores}theirs.ics', 'water', 'SUMMARY:Changed')
    changed = etag(client, f'{chores}theirs.ics')

    with pytest.raises(Conflict):
        store.delete(task)

    assert etag(client, f'{chores}theirs.ics') == changed


def test_delete_of_a_task_another_client_deleted_is_a_conflict(client: httpx2.Client, chores: str, store: _Store):
    put_task(client, f'{chores}theirs.ics', 'water')
    [task] = store.load().tasks
    delete_object(client, f'{chores}theirs.ics')

    with pytest.raises(Conflict):
        store.delete(task)


def test_delete_of_a_task_the_store_never_returned_is_a_conflict(client: httpx2.Client, chores: str, store: _Store):
    put_task(client, f'{chores}theirs.ics', 'water')
    tag = etag(client, f'{chores}theirs.ics')

    with pytest.raises(Conflict):
        store.delete(Task('chores', 'water', tag, 'water'))

    assert etag(client, f'{chores}theirs.ics') == tag


def test_a_second_delete_is_a_conflict(store: _Store):
    created = store.create(_task())
    store.delete(created)

    with pytest.raises(Conflict):
        store.delete(created)


def test_a_task_created_then_deleted_is_never_reported(client: httpx2.Client, chores: str, store: _Store):
    token = store.load().token

    store.delete(store.create(_task()))

    assert objects_by_uid(client, chores) == {}
    assert _is_empty(store.delta(token))


def test_writes_leave_the_token_in_force(store: _Store):
    token = store.load().token

    created = store.create(_task())
    after_create = store.delta(token)
    store.delete(created)
    after_delete = store.delta(after_create.token)

    assert (after_create.upserted, after_delete.removed) == ((created,), ('water',))


def test_a_created_task_another_client_deleted_is_removed_once(client: httpx2.Client, chores: str, store: _Store):
    token = store.load().token
    _ = store.create(_task())
    delete_object(client, objects_by_uid(client, chores)['water'])

    delta = store.delta(token)

    assert (delta.upserted, delta.removed) == ((), ('water',))
    assert _is_empty(store.delta(delta.token))


def test_delete_of_a_created_task_another_client_deleted_is_a_conflict(
    client: httpx2.Client, chores: str, store: _Store
):
    token = store.load().token
    created = store.create(_task())
    delete_object(client, objects_by_uid(client, chores)['water'])

    with pytest.raises(Conflict):
        store.delete(created)

    assert store.delta(token).removed == ('water',)


def test_a_created_task_another_client_changed_is_upserted_once(client: httpx2.Client, chores: str, store: _Store):
    token = store.load().token
    _ = store.create(_task())
    url = objects_by_uid(client, chores)['water']
    put_task(client, url, 'water', 'SUMMARY:Water the ferns')

    delta = store.delta(token)

    assert [(task.summary, task.etag) for task in delta.upserted] == [('Water the ferns', etag(client, url))]
    assert delta.removed == ()


def test_a_put_or_delete_that_fails_is_a_store_error(caldav_server: CalDavAccount, client: httpx2.Client, chores: str):
    put_task(client, f'{chores}theirs.ics', 'water')

    with httpx2.Client(base_url=caldav_server.url, trust_env=False) as upstream:
        proxy = Proxy(upstream)
        url = urljoin(proxy.url, urlsplit(caldav_server.url).path)
        with _open(CalDavConfig(url, caldav_server.username, caldav_server.password, ())) as store:
            # The list is discovered and the task's href held before the proxy stops.
            with serving(proxy):
                [task] = store.load().tasks
            with pytest.raises(StoreError) as created:
                _ = store.create(_task('new'))
            with pytest.raises(StoreError) as deleted:
                store.delete(task)

    assert str(created.value).startswith('PUT ')
    assert str(deleted.value).startswith('DELETE ')
    assert caldav_server.password not in f'{created.value}{deleted.value}'
