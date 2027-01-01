"""Creating, updating and deleting tasks on the server."""

import asyncio
import re
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urljoin, urlsplit

import httpx2
import pytest

from calcify.model.config import CalDavConfig
from calcify.model.duration import CalendarDuration
from calcify.model.ports import (
    Conflict,
    DeltaSync,
    FullSync,
    NotFound,
    StoreError,
    SyncToken,
    UnwritableTask,
    WritableTaskStore,
)
from calcify.model.tasks import Alarm, ListId, Task, TaskStatus
from calcify.store import open_store
from calcify.store.store import CalDavStore
from tests.support.account import TIMEZONE, UNREADABLE, account_config, put_task
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import delete_object, etag, make_calendar, object_lines, objects_by_uid
from tests.support.stand_in import Proxy, Reply, serving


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

    def update(self, task: Task) -> Task:
        return self.runner.run(self.store.update(task))

    def delete(self, task: Task) -> None:
        self.runner.run(self.store.delete(task))


def _now() -> datetime:
    return datetime.now(UTC)


@contextmanager
def _open(config: CalDavConfig, now: Callable[[], datetime] = _now) -> Generator[_Store]:
    """`now` is called between an update's read and its write, so a test can act as another client there."""
    context = open_store(config, TIMEZONE, now=now)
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
        _ = store.update(Task(list_id, 'there', tag, 'changed'))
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


def test_a_write_to_an_unreachable_server_is_a_store_error(
    caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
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
            with pytest.raises(StoreError) as updated:
                _ = store.update(replace(task, summary='Changed'))
            with pytest.raises(StoreError) as deleted:
                store.delete(task)

    assert str(created.value).startswith('PUT ')
    assert str(updated.value).startswith('REPORT ')  # an update reads first
    assert str(deleted.value).startswith('DELETE ')
    assert caldav_server.password not in f'{created.value}{updated.value}{deleted.value}'


def test_an_update_whose_put_fails_is_a_store_error(caldav_server: CalDavAccount, client: httpx2.Client, chores: str):
    put_task(client, f'{chores}theirs.ics', 'water')

    with httpx2.Client(base_url=caldav_server.url, trust_env=False) as upstream, serving(Proxy(upstream)) as proxy:
        # Only a PUT sends the task itself, so the reads are passed on.
        proxy.intercept = lambda request: Reply(501, 'no', 'text/plain') if 'BEGIN:VTODO' in request.body else None
        url = urljoin(proxy.url, urlsplit(caldav_server.url).path)
        with _open(CalDavConfig(url, caldav_server.username, caldav_server.password, ())) as store:
            [task] = store.load().tasks
            with pytest.raises(StoreError) as updated:
                _ = store.update(replace(task, summary='Changed'))

    assert str(updated.value).startswith('PUT ')


def test_the_proxy_keeps_the_conditions_of_a_write(caldav_server: CalDavAccount, client: httpx2.Client, chores: str):
    def change_first() -> datetime:
        put_task(client, objects_by_uid(client, chores)['new'], 'new', 'SUMMARY:Theirs')
        return _now()

    with httpx2.Client(base_url=caldav_server.url, trust_env=False) as upstream, serving(Proxy(upstream)) as proxy:
        url = urljoin(proxy.url, urlsplit(caldav_server.url).path)
        config = CalDavConfig(url, caldav_server.username, caldav_server.password, ())
        with _open(config) as first:
            created = first.create(_task('new'))
        # A second store holds no href for the UID, so only the server can refuse.
        with _open(config) as second, pytest.raises(Conflict):
            _ = second.create(replace(_task('new'), summary='Second'))
        with _open(config) as third:
            [held] = third.load().tasks
        assert held == created
        with _open(config, now=change_first) as fourth:
            [task] = fourth.load().tasks
            with pytest.raises(Conflict):
                _ = fourth.update(replace(task, summary='Ours'))

    assert 'SUMMARY:Theirs' in object_lines(client, objects_by_uid(client, chores)['new'])


def test_the_opened_store_is_a_writable_task_store(store: _Store):
    writable: WritableTaskStore = store.store

    assert writable is store.store


def test_update_keeps_every_line_calcify_does_not_model(client: httpx2.Client, chores: str, store: _Store):
    url = f'{chores}theirs.ics'
    # An alarm after the due date is one calcify can't read.
    alarm = ('BEGIN:VALARM', 'ACTION:DISPLAY', 'DESCRIPTION:Late', 'TRIGGER;RELATED=END:PT1H', 'END:VALARM')
    put_task(client, url, 'water', 'DUE:20261205T170000Z', 'X-APPLE-SORT-ORDER:12', 'LOCATION:Porch', *alarm)
    before = object_lines(client, url)
    [task] = store.load().tasks

    _ = store.update(replace(task, summary='Water the ferns'))

    after = object_lines(client, url)
    rewritten = ('SUMMARY', 'DTSTAMP', 'LAST-MODIFIED')
    assert task.alarm is None
    assert 'SUMMARY:Water the ferns' in after
    assert [line for line in after if not line.startswith(rewritten)] == [
        line for line in before if not line.startswith(rewritten)
    ]


def test_update_returns_the_new_etag_and_the_next_sync_gives_the_task(
    client: httpx2.Client, chores: str, store: _Store
):
    url = f'{chores}theirs.ics'
    put_task(client, url, 'water')
    loaded = store.load()
    [task] = loaded.tasks

    updated = store.update(replace(task, summary='Water the ferns'))
    delta = store.delta(loaded.token)

    assert updated == replace(task, summary='Water the ferns', etag=etag(client, url))
    assert updated.etag != task.etag
    assert (delta.upserted, delta.removed) == ((updated,), ())


_DAY = date(2026, 12, 5)
_NOON = datetime(2026, 12, 5, 12, tzinfo=TIMEZONE)
_DUE_AT_NOON = replace(_task(), due=_NOON)


@pytest.mark.parametrize(
    ('given', 'field', 'values'),
    [
        (_task(), 'summary', ('Water the ferns', 'Water the cacti', '')),
        (_task(), 'description', ('Front room', 'Hall', None)),
        (_task(), 'due', (_DAY, _NOON, None)),
        (_task(), 'start', (_DAY, _NOON, None)),
        (_task(), 'status', (TaskStatus.COMPLETED, TaskStatus.CANCELLED, TaskStatus.NEEDS_ACTION)),
        (_task(), 'completed', (_NOON, _NOON + timedelta(days=1), None)),
        (_task(), 'priority', (1, 9, 0)),
        (_task(), 'categories', (('home',), ('home', 'plants'), ())),
        (_DUE_AT_NOON, 'alarm', (Alarm(CalendarDuration(seconds=3600)), Alarm(CalendarDuration(days=1)), None)),
        (_task(), 'template_id', ('water-plants', 'water-ferns', None)),
        (_task(), 'prev_uid', ('earlier', 'earliest', None)),
        (_task(), 'assignee', ('dan', 'dana', None)),
        (_task(), 'one_time', (True, False)),
    ],
)
def test_update_sets_changes_and_clears_a_field(store: _Store, given: Task, field: str, values: tuple[object, ...]):
    task = store.create(given)

    for value in values:
        wanted = replace(task, **{field: value})
        task = store.update(wanted)

        assert task == replace(wanted, etag=task.etag)


def test_update_of_a_task_another_client_changed_is_a_conflict(client: httpx2.Client, chores: str, store: _Store):
    url = f'{chores}theirs.ics'
    put_task(client, url, 'water')
    [task] = store.load().tasks
    put_task(client, url, 'water', 'SUMMARY:Changed')
    theirs = (object_lines(client, url), etag(client, url))

    with pytest.raises(Conflict):
        _ = store.update(replace(task, summary='Ours'))

    assert (object_lines(client, url), etag(client, url)) == theirs


def test_a_change_between_the_read_and_the_write_is_a_conflict(
    caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    url = f'{chores}theirs.ics'
    put_task(client, url, 'water')

    def change() -> datetime:
        put_task(client, url, 'water', 'SUMMARY:Changed')
        return _now()

    with _open(account_config(caldav_server), now=change) as store:
        [task] = store.load().tasks
        with pytest.raises(Conflict):
            _ = store.update(replace(task, summary='Ours'))

    assert 'SUMMARY:Changed' in object_lines(client, url)


def test_update_of_a_task_another_client_deleted_does_not_recreate_it(
    client: httpx2.Client, chores: str, store: _Store
):
    put_task(client, f'{chores}theirs.ics', 'water')
    [task] = store.load().tasks
    delete_object(client, f'{chores}theirs.ics')

    with pytest.raises(Conflict):
        _ = store.update(replace(task, summary='Ours'))

    assert objects_by_uid(client, chores) == {}


def test_update_of_a_task_the_store_never_returned_is_a_conflict(client: httpx2.Client, chores: str, store: _Store):
    put_task(client, f'{chores}theirs.ics', 'water')
    tag = etag(client, f'{chores}theirs.ics')

    with pytest.raises(Conflict):
        _ = store.update(Task('chores', 'water', tag, 'Ours'))

    assert etag(client, f'{chores}theirs.ics') == tag


def test_completing_removes_percent_complete(client: httpx2.Client, chores: str, store: _Store):
    url = f'{chores}theirs.ics'
    put_task(client, url, 'water', 'PERCENT-COMPLETE:50')
    [task] = store.load().tasks

    _ = store.update(replace(task, status=TaskStatus.COMPLETED, completed=datetime(2026, 12, 5, 12, tzinfo=UTC)))

    lines = object_lines(client, url)
    assert {'STATUS:COMPLETED', 'COMPLETED:20261205T120000Z'} <= set(lines)
    assert not [line for line in lines if line.startswith('PERCENT-COMPLETE')]


def test_reopening_removes_percent_complete_and_the_completion_time(client: httpx2.Client, chores: str, store: _Store):
    url = f'{chores}theirs.ics'
    put_task(client, url, 'water', 'STATUS:COMPLETED', 'COMPLETED:20261204T120000Z', 'PERCENT-COMPLETE:100')
    assert 'PERCENT-COMPLETE:100' in object_lines(client, url)
    [task] = store.load().tasks

    _ = store.update(replace(task, status=TaskStatus.NEEDS_ACTION, completed=None))

    lines = object_lines(client, url)
    assert 'STATUS:NEEDS-ACTION' in lines
    assert not [line for line in lines if line.startswith(('COMPLETED', 'PERCENT-COMPLETE'))]


def test_update_of_an_unwritable_task_leaves_the_object(client: httpx2.Client, chores: str, store: _Store):
    created = store.create(_task())

    with pytest.raises(UnwritableTask):
        _ = store.update(replace(created, priority=10))

    assert etag(client, objects_by_uid(client, chores)['water']) == created.etag


def test_update_of_an_object_calcify_cannot_read_is_a_store_error(client: httpx2.Client, chores: str, store: _Store):
    url = f'{chores}theirs.ics'
    put_task(client, url, 'water')
    [task] = store.load().tasks
    put_task(client, url, 'water', *UNREADABLE)
    tag = etag(client, url)

    with pytest.raises(StoreError, match='could not be read'):
        _ = store.update(replace(task, etag=tag, summary='Ours'))

    assert etag(client, url) == tag


def test_a_task_can_be_updated_twice(client: httpx2.Client, chores: str, store: _Store):
    put_task(client, f'{chores}theirs.ics', 'water')
    [task] = store.load().tasks

    first = store.update(replace(task, summary='Water the ferns'))
    second = store.update(replace(first, priority=1))

    assert second == replace(task, summary='Water the ferns', priority=1, etag=etag(client, f'{chores}theirs.ics'))


def test_a_created_task_can_be_updated_with_no_sync_between(client: httpx2.Client, chores: str, store: _Store):
    created = store.create(_task())

    updated = store.update(replace(created, summary='Water the ferns'))

    url = objects_by_uid(client, chores)['water']
    assert updated == replace(created, summary='Water the ferns', etag=etag(client, url))


def test_update_of_a_created_task_another_client_deleted_is_a_conflict(
    client: httpx2.Client, chores: str, store: _Store
):
    token = store.load().token
    created = store.create(_task())
    delete_object(client, objects_by_uid(client, chores)['water'])

    with pytest.raises(Conflict):
        _ = store.update(replace(created, summary='Water the ferns'))

    assert store.delta(token).removed == ('water',)
    assert objects_by_uid(client, chores) == {}
