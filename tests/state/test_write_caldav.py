"""Writing through the local copy to a real CalDAV server."""

import asyncio
from collections.abc import AsyncGenerator, Callable, Coroutine, Iterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime

import httpx2
import pytest

from calcify.model.changes import TaskAdded, TaskDeleted, TaskUpdated
from calcify.model.ports import Conflict, NotFound, Subscription, WrongStatus
from calcify.model.tasks import Task, TaskState, TaskStatus
from calcify.state import State, load_state
from calcify.store import open_store
from tests.state.helpers import pending, task
from tests.support.account import TIMEZONE, account_config, put_task
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import (
    dav_client,
    delete_object,
    etag,
    make_calendar,
    object_lines,
    objects_by_uid,
)

LIMIT = 60
"""Seconds for a whole test. Generous, so that a slow server can't fail it."""


@pytest.fixture
def client(caldav_server: CalDavAccount) -> Iterator[httpx2.Client]:
    """Another client of the test's account."""
    with dav_client(caldav_server) as client:
        yield client


@pytest.fixture
def chores(client: httpx2.Client) -> str:
    """The URL of the list `chores`."""
    return make_calendar(client, 'chores')


@asynccontextmanager
async def _subscribed(account: CalDavAccount) -> AsyncGenerator[tuple[State, Subscription]]:
    """The local copy of the account, without the list `hidden`, and a subscriber to it."""
    config = account_config(account, exclude=('hidden',))
    async with asyncio.timeout(LIMIT), open_store(config, TIMEZONE) as store:
        state = await load_state(store)
        async with state.subscribe() as subscription:
            yield state, subscription


def _rename(held: Task) -> Task:
    return replace(held, summary='Water the ferns')


def test_the_server_holds_what_the_subscriber_is_told(caldav_server: CalDavAccount, client: httpx2.Client, chores: str):
    async def run():
        async with _subscribed(caldav_server) as (state, subscription):
            created = await state.create(task('a'))
            url = objects_by_uid(client, chores)['a']
            assert await pending(subscription) == [TaskAdded(created)]
            assert etag(client, url) == created.etag
            assert f'SUMMARY:{created.summary}' in object_lines(client, url)

            changed = await state.change('chores', 'a', _rename, if_match=created.etag)
            assert await pending(subscription) == [TaskUpdated(created, changed)]
            assert etag(client, url) == changed.etag
            assert 'SUMMARY:Water the ferns' in object_lines(client, url)

            await state.delete('chores', 'a', if_match=changed.etag)
            assert await pending(subscription) == [TaskDeleted(changed)]
            assert objects_by_uid(client, chores) == {}

    asyncio.run(run())


def test_a_one_time_task_keeps_its_mark_and_creation_time(
    caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    async def run():
        async with _subscribed(caldav_server) as (state, _):
            created = await state.create(replace(task('a'), one_time=True))
            completed = await state.change('chores', 'a', _complete, if_match=created.etag)
            async with _subscribed(caldav_server) as (fresh, _):
                (loaded,) = fresh.tasks()

            assert created.created is not None and created.modified is not None and completed.modified is not None
            assert completed.modified >= created.modified
            for held in (created, completed, loaded):
                assert (held.one_time, held.created) == (True, created.created)
            assert loaded.modified == completed.modified
            assert 'X-CALCIFY-ONE-TIME:yes' in object_lines(client, objects_by_uid(client, chores)['a'])

    asyncio.run(run())


def test_a_blocked_reason_goes_beside_another_clients_comments(
    caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    url = f'{chores}a.ics'
    theirs = ['COMMENT:First of theirs', 'COMMENT:Second of theirs']
    put_task(client, url, 'a', *theirs)
    reason = 'No bags, no tags; see C:\\bags'

    def comments() -> list[str]:
        return [line for line in object_lines(client, url) if line.startswith('COMMENT')]

    def block(held: Task) -> Task:
        return replace(held, state=TaskState.BLOCKED, blocked_reason=reason)

    def unblock(held: Task) -> Task:
        return replace(held, state=None, blocked_reason=None)

    async def run():
        async with _subscribed(caldav_server) as (state, _):
            blocked = await state.change('chores', 'a', block, if_match=None)
            assert blocked.blocked_reason == reason
            async with _subscribed(caldav_server) as (_, fresh):
                (loaded,) = fresh.open_tasks
                assert (loaded.state, loaded.blocked_reason) == (TaskState.BLOCKED, reason)

            _ = await state.change('chores', 'a', unblock, if_match=blocked.etag)

    asyncio.run(run())

    assert comments() == theirs
    assert not [line for line in object_lines(client, url) if line.startswith('X-CALCIFY-STATE')]


def test_a_write_that_fails_a_check_is_not_sent(caldav_server: CalDavAccount, client: httpx2.Client, chores: str):
    put_task(client, f'{chores}open.ics', 'open')
    put_task(client, f'{chores}done.ics', 'done', 'STATUS:COMPLETED', 'COMPLETED:20261201T090000Z')
    before = {name: etag(client, f'{chores}{name}.ics') for name in ('open', 'done')}

    def change(current: Task) -> Task:
        raise AssertionError(f'called with {current}')

    async def run():
        async with _subscribed(caldav_server) as (state, _):
            with pytest.raises(Conflict):
                _ = await state.change('chores', 'open', change, if_match='"stale"')
            with pytest.raises(WrongStatus):
                await state.delete('chores', 'done', if_match=before['done'])

    asyncio.run(run())

    assert {name: etag(client, f'{chores}{name}.ics') for name in before} == before


def test_a_change_after_another_clients_write_is_a_conflict(
    caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    url = f'{chores}a.ics'
    put_task(client, url, 'a')

    async def run():
        async with _subscribed(caldav_server) as (state, subscription):
            (held,) = subscription.open_tasks
            put_task(client, url, 'a', 'SUMMARY:Theirs')

            with pytest.raises(Conflict):
                _ = await state.change('chores', 'a', _rename, if_match=held.etag)

            theirs = replace(held, summary='Theirs', etag=etag(client, url))
            assert await pending(subscription) == [TaskUpdated(held, theirs)]
            assert 'SUMMARY:Theirs' in object_lines(client, url)

    asyncio.run(run())


def _complete(held: Task) -> Task:
    return replace(held, status=TaskStatus.COMPLETED, completed=datetime(2026, 12, 1, 9, tzinfo=UTC))


def test_a_change_without_if_match_is_reapplied_to_another_clients_write(
    caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    url = f'{chores}a.ics'
    put_task(client, url, 'a')

    async def run():
        async with _subscribed(caldav_server) as (state, _):
            put_task(client, url, 'a', 'SUMMARY:Theirs')

            completed = await state.change('chores', 'a', _complete, if_match=None)

            assert (completed.status, completed.summary) == (TaskStatus.COMPLETED, 'Theirs')
            assert etag(client, url) == completed.etag
            assert {'STATUS:COMPLETED', 'SUMMARY:Theirs'} <= set(object_lines(client, url))

    asyncio.run(run())


def test_a_change_without_if_match_to_a_created_task_that_another_client_deleted(
    caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    async def run():
        async with _subscribed(caldav_server) as (state, subscription):
            created = await state.create(task('a'))
            delete_object(client, objects_by_uid(client, chores)['a'])

            with pytest.raises(NotFound):
                _ = await state.change('chores', 'a', _complete, if_match=None)
            assert await pending(subscription) == [TaskAdded(created), TaskDeleted(created)]
            assert objects_by_uid(client, chores) == {}

    asyncio.run(run())


def test_a_change_without_if_match_to_a_loaded_task_that_another_client_deleted(
    caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    url = f'{chores}a.ics'
    put_task(client, url, 'a')

    async def run():
        async with _subscribed(caldav_server) as (state, subscription):
            (held,) = subscription.open_tasks
            delete_object(client, url)

            with pytest.raises(NotFound):
                _ = await state.change('chores', 'a', _complete, if_match=None)
            assert await pending(subscription) == [TaskDeleted(held)]

    asyncio.run(run())


def test_create_in_an_excluded_list_is_not_found(caldav_server: CalDavAccount, client: httpx2.Client, chores: str):
    hidden = make_calendar(client, 'hidden')

    async def run():
        async with _subscribed(caldav_server) as (state, _):
            with pytest.raises(NotFound):
                _ = await state.create(task('a', 'hidden'))

    asyncio.run(run())

    assert objects_by_uid(client, hidden) == {}


def test_a_created_task_deleted_by_another_client_is_deleted_by_the_next_sync(
    caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    async def run():
        async with _subscribed(caldav_server) as (state, subscription):
            created = await state.create(task('a'))
            delete_object(client, objects_by_uid(client, chores)['a'])
            await state.sync()

            assert await pending(subscription) == [TaskAdded(created), TaskDeleted(created)]
            async with state.subscribe() as later:
                assert later.open_tasks == ()

    asyncio.run(run())


def _change(state: State, held: Task) -> Coroutine[object, object, object]:
    return state.change(held.list_id, held.uid, _rename, if_match=held.etag)


def _delete(state: State, held: Task) -> Coroutine[object, object, object]:
    return state.delete(held.list_id, held.uid, if_match=held.etag)


@pytest.mark.parametrize('write', [_change, _delete])
def test_a_write_to_a_created_task_that_another_client_deleted(
    caldav_server: CalDavAccount,
    client: httpx2.Client,
    chores: str,
    write: Callable[[State, Task], Coroutine[object, object, object]],
):
    async def run():
        async with _subscribed(caldav_server) as (state, subscription):
            created = await state.create(task('a'))
            delete_object(client, objects_by_uid(client, chores)['a'])

            with pytest.raises(Conflict):
                _ = await write(state, created)
            assert await pending(subscription) == [TaskAdded(created), TaskDeleted(created)]
            with pytest.raises(NotFound):
                _ = await write(state, created)

    asyncio.run(run())
