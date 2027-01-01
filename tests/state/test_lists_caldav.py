"""Task lists made, renamed and deleted on a real CalDAV server while the local copy is running."""

import asyncio
from collections.abc import AsyncGenerator, Iterator
from contextlib import asynccontextmanager
from dataclasses import replace

import httpx2
import pytest

from calcify.model.changes import ListAdded, ListRemoved, ListUpdated, TaskAdded, TaskDeleted
from calcify.model.ports import NotFound, Subscription
from calcify.model.tasks import TaskList
from calcify.state import State, load_state
from calcify.store import open_store
from tests.state.helpers import pending, task
from tests.support.account import TIMEZONE, account_config, put_task, warnings
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import dav_client, delete_calendar, make_calendar, objects_by_uid, rename_calendar

LIMIT = 60
"""Seconds for a whole test. Generous, so that a slow server can't fail it."""


@pytest.fixture
def client(caldav_server: CalDavAccount) -> Iterator[httpx2.Client]:
    """Another client of the test's account."""
    with dav_client(caldav_server) as client:
        yield client


@asynccontextmanager
async def _subscribed(
    account: CalDavAccount, caplog: pytest.LogCaptureFixture, *, only: tuple[str, ...] = ()
) -> AsyncGenerator[tuple[State, Subscription]]:
    """The local copy of the account and a subscriber to it: of the lists in `only`, or else of all but `hidden`.

    What was logged while loading is cleared.
    """
    config = account_config(account, only=only) if only else account_config(account, exclude=('hidden',))
    async with asyncio.timeout(LIMIT), open_store(config, TIMEZONE) as store:
        state = await load_state(store)
        caplog.clear()
        async with state.subscribe() as subscription:
            yield state, subscription


def test_a_list_made_by_another_client_is_published_and_can_be_written_to(
    caldav_server: CalDavAccount, client: httpx2.Client, caplog: pytest.LogCaptureFixture
):
    async def run():
        async with _subscribed(caldav_server, caplog) as (state, subscription):
            garden = make_calendar(client, 'garden', name='Garden')
            put_task(client, f'{garden}weed.ics', 'weed')
            await state.sync()

            listed, added = await pending(subscription)
            assert listed == ListAdded(TaskList('garden', 'Garden'))
            assert isinstance(added, TaskAdded)
            assert (added.task.list_id, added.task.uid) == ('garden', 'weed')
            assert warnings(caplog) == []

            _ = await state.create(task('mow', 'garden'))
            assert 'mow' in objects_by_uid(client, garden)

    asyncio.run(run())


def test_a_rename_by_another_client_is_published_alone(
    caldav_server: CalDavAccount, client: httpx2.Client, caplog: pytest.LogCaptureFixture
):
    chores = make_calendar(client, 'chores', name='Chores')
    put_task(client, f'{chores}held.ics', 'held')

    async def run():
        async with _subscribed(caldav_server, caplog) as (state, subscription):
            rename_calendar(client, chores, 'House')
            await state.sync()

            assert await pending(subscription) == [
                ListUpdated(TaskList('chores', 'Chores'), TaskList('chores', 'House'))
            ]

    asyncio.run(run())


def _calendars_to_delete_from(client: httpx2.Client) -> tuple[str, str]:
    """Make the calendar `chores`, which stays, then `garden` holding the task `weed`. Returns their URLs.

    The one that stays is made first: Stalwart does not delete an account's default calendar.
    """
    chores = make_calendar(client, 'chores', name='Chores')
    garden = make_calendar(client, 'garden', name='Garden')
    put_task(client, f'{garden}weed.ics', 'weed')
    return chores, garden


def test_a_list_deleted_by_another_client_is_removed(
    caldav_server: CalDavAccount, client: httpx2.Client, caplog: pytest.LogCaptureFixture
):
    chores, garden = _calendars_to_delete_from(client)

    async def run():
        async with _subscribed(caldav_server, caplog) as (state, subscription):
            [weed] = subscription.open_tasks
            delete_calendar(client, garden)
            await state.sync()

            assert await pending(subscription) == [TaskDeleted(weed), ListRemoved(TaskList('garden', 'Garden'))]
            assert warnings(caplog) == []
            with pytest.raises(NotFound):
                _ = await state.create(task('mow', 'garden'))

            put_task(client, f'{chores}sweep.ics', 'sweep')
            await state.sync()

            [added] = await pending(subscription)
            assert isinstance(added, TaskAdded)
            assert (added.task.list_id, added.task.uid) == ('chores', 'sweep')

    asyncio.run(run())


def test_a_calendar_made_again_is_published_with_its_new_task_and_can_be_written_to(
    caldav_server: CalDavAccount, client: httpx2.Client, caplog: pytest.LogCaptureFixture
):
    _, garden = _calendars_to_delete_from(client)

    async def run():
        async with _subscribed(caldav_server, caplog) as (state, subscription):
            delete_calendar(client, garden)
            await state.sync()
            _ = await pending(subscription)

            again = make_calendar(client, 'garden', name='Garden')
            put_task(client, f'{again}mow.ics', 'mow')
            await state.sync()

            listed, added = await pending(subscription)
            assert listed == ListAdded(TaskList('garden', 'Garden'))
            assert isinstance(added, TaskAdded)
            assert added.task.uid == 'mow'
            async with state.subscribe() as after:
                assert [held for held in after.open_tasks if held.list_id == 'garden'] == [added.task]

            changed = await state.change(
                'garden', 'mow', lambda held: replace(held, summary='Mow again'), if_match=added.task.etag
            )
            assert changed.summary == 'Mow again'

    asyncio.run(run())


def test_an_excluded_list_and_a_calendar_of_events_are_not_published(
    caldav_server: CalDavAccount, client: httpx2.Client, caplog: pytest.LogCaptureFixture
):
    async def run():
        async with _subscribed(caldav_server, caplog) as (state, subscription):
            _ = make_calendar(client, 'hidden')
            _ = make_calendar(client, 'meetings', 'VEVENT')
            await state.sync()

            assert await pending(subscription) == []
            assert warnings(caplog) == []
            for list_id in ('hidden', 'meetings'):
                with pytest.raises(NotFound):
                    _ = await state.create(task('a', list_id))

    asyncio.run(run())


def test_only_the_named_lists_are_published_also_one_made_later(
    caldav_server: CalDavAccount, client: httpx2.Client, caplog: pytest.LogCaptureFixture
):
    _ = make_calendar(client, 'chores', name='Chores')

    async def run():
        async with _subscribed(caldav_server, caplog, only=('chores', 'garden')) as (state, subscription):
            pantry = make_calendar(client, 'pantry')
            put_task(client, f'{pantry}stock.ics', 'stock')
            await state.sync()

            assert await pending(subscription) == []
            with pytest.raises(NotFound):
                _ = await state.create(task('shop', 'pantry'))

            garden = make_calendar(client, 'garden', name='Garden')
            put_task(client, f'{garden}weed.ics', 'weed')
            await state.sync()

            listed, added = await pending(subscription)
            assert listed == ListAdded(TaskList('garden', 'Garden'))
            assert isinstance(added, TaskAdded)
            assert (added.task.list_id, added.task.uid) == ('garden', 'weed')
            assert warnings(caplog) == []

            _ = await state.create(task('mow', 'garden'))
            assert 'mow' in objects_by_uid(client, garden)

    asyncio.run(run())


def test_with_no_named_list_the_copy_waits_for_one(
    caldav_server: CalDavAccount, client: httpx2.Client, caplog: pytest.LogCaptureFixture
):
    _ = make_calendar(client, 'chores', name='Chores')

    async def run():
        async with _subscribed(caldav_server, caplog, only=('garden',)) as (state, subscription):
            assert subscription.lists == ()

            _ = make_calendar(client, 'garden', name='Garden')
            await state.sync()

            assert await pending(subscription) == [ListAdded(TaskList('garden', 'Garden'))]

    asyncio.run(run())


def test_syncs_do_not_warn_again_about_an_excluded_list_that_is_missing(
    caldav_server: CalDavAccount, caplog: pytest.LogCaptureFixture
):
    async def run():
        async with _subscribed(caldav_server, caplog) as (state, _):
            for _round in range(3):
                await state.sync()

            assert warnings(caplog) == []

    asyncio.run(run())
