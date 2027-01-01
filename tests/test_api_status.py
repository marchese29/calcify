"""``GET /api/status``, over a local copy of an in-memory store."""

import asyncio
from dataclasses import dataclass, replace
from datetime import UTC, datetime

import pytest

from calcify.api import Context
from calcify.model.changes import SyncCause
from calcify.model.ports import StoreError
from tests.state.helpers import CHORES, WatchedStore
from tests.support.api import serving_tasks

BEGAN = datetime(2027, 1, 6, 8, tzinfo=UTC)


def _began() -> datetime:
    return BEGAN


@dataclass(frozen=True)
class Push:
    """A ``PushStream`` in one state."""

    connected: bool
    healthy: bool


def test_before_the_first_pass_and_without_push(attached: Context):
    async def run():
        async with serving_tasks(attached, WatchedStore()) as (client, _):
            response = await client.get('/api/status')

        assert response.status_code == 200
        assert response.json() == {'syncs': 0, 'last_sync': None, 'push': None}

    asyncio.run(run())


@pytest.mark.parametrize('cause', SyncCause)
def test_the_last_pass_is_told_with_its_cause(attached: Context, cause: SyncCause):
    async def run():
        async with serving_tasks(attached, WatchedStore(), now=_began) as (client, state):
            await state.sync(SyncCause.POLL)
            await state.sync(cause)

            status = (await client.get('/api/status')).json()

        assert status['syncs'] == 2
        assert status['last_sync'] == {'began': '2027-01-06T08:00:00Z', 'complete': True, 'cause': cause.value}

    asyncio.run(run())


@pytest.mark.parametrize('error', [StoreError('down'), RuntimeError('a bug')], ids=['a list fails', 'the pass raises'])
def test_a_pass_that_failed_is_counted_and_not_complete(attached: Context, error: Exception):
    async def run():
        store = WatchedStore()
        async with serving_tasks(attached, store, now=_began) as (client, state):
            store.failures[CHORES.id] = error
            _ = await asyncio.gather(state.sync(SyncCause.POLL), return_exceptions=True)

            status = (await client.get('/api/status')).json()

        assert status['syncs'] == 1
        assert status['last_sync'] == {'began': '2027-01-06T08:00:00Z', 'complete': False, 'cause': 'poll'}

    asyncio.run(run())


@pytest.mark.parametrize('push', [Push(False, False), Push(True, False), Push(True, True)])
def test_the_push_stream_is_told_where_push_is_set_up(attached: Context, push: Push):
    async def run():
        async with serving_tasks(replace(attached, push=push), WatchedStore()) as (client, _):
            status = (await client.get('/api/status')).json()

        assert status['push'] == {'connected': push.connected, 'healthy': push.healthy}

    asyncio.run(run())
