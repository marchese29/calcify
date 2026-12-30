"""The task routes, over a local copy of a real CalDAV server."""

import asyncio
from collections.abc import AsyncGenerator, Iterator
from contextlib import asynccontextmanager

import httpx2
import pytest

from calcify.api import Context
from calcify.model.ports import WritableTaskStore
from calcify.store import open_store
from tests.support.account import TIMEZONE, account_config
from tests.support.api import EVERY_FIELD, every_field_task, serving_tasks
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import dav_client, etag, make_calendar, object_lines, objects_by_uid

LIMIT = 60
"""Seconds for a whole test. Generous, so that a slow server can't fail it."""

TASKS = '/lists/chores/tasks'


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
async def _serving(
    context: Context, account: CalDavAccount
) -> AsyncGenerator[tuple[httpx2.AsyncClient, WritableTaskStore]]:
    async with asyncio.timeout(LIMIT), open_store(account_config(account), TIMEZONE) as store:
        async with serving_tasks(context, store) as (calcify, _):
            yield calcify, store


def test_an_unwritable_task_is_refused_and_not_stored(
    attached: Context, caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    async def run():
        async with _serving(attached, caldav_server) as (calcify, _):
            response = await calcify.post(TASKS, json={'summary': 'Bins', 'alarm': {}})

            assert response.status_code == 422
            assert objects_by_uid(client, chores) == {}

    asyncio.run(run())


def test_the_etag_returned_is_the_servers(
    attached: Context, caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    async def run():
        async with _serving(attached, caldav_server) as (calcify, _):
            response = await calcify.post(TASKS, json={'summary': 'Bins', 'due': '2027-01-02T09:30:00Z'})

            assert response.status_code == 201
            url = objects_by_uid(client, chores)[response.json()['uid']]
            assert response.json()['etag'] == etag(client, url)

    asyncio.run(run())


def test_every_field_survives_the_server(
    attached: Context, caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    async def run():
        async with _serving(attached, caldav_server) as (calcify, store):
            response = await calcify.post(TASKS, json=EVERY_FIELD)

            assert response.status_code == 201
            written = response.json()
            (loaded,) = (await store.load('chores')).tasks
            assert loaded == every_field_task('chores', written['uid'], written['etag'])
            lines = object_lines(client, objects_by_uid(client, chores)[written['uid']])
            assert lines.count('BEGIN:VALARM') == 1
            assert 'X-CALCIFY-ASSIGNEE:dan' in lines

    asyncio.run(run())
