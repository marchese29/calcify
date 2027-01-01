"""The skip and unskip routes, over a local copy of a real CalDAV server."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import date

import httpx2
import pytest

from calcify.api import Context
from calcify.model.templates import CalendarSchedule, CreateAction, SameDay, ScheduleDue
from calcify.store import open_store
from tests.support.account import TIMEZONE, account_config, put_task
from tests.support.api import a_template, serving_tasks
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import etag, make_calendar, object_lines, objects_by_uid
from tests.support.clock import Clock

LIMIT = 60
"""Seconds for a whole test. Generous, so that a slow server can't fail it."""

SKIP = '/api/lists/chores/tasks/bin/skip'
UNSKIP = '/api/lists/chores/tasks/bin/unskip'
ALARM = ('BEGIN:VALARM', 'ACTION:DISPLAY', 'DESCRIPTION:Due', 'TRIGGER;RELATED=END:-PT5M', 'END:VALARM')


@pytest.fixture
def context(attached: Context, clock: Clock) -> Context:
    """The template ``bins`` is on Tuesdays and creates itself in ``errands``."""
    again = CreateAction('bins', ScheduleDue(), 'errands')
    tuesdays = CalendarSchedule('FREQ=WEEKLY;BYDAY=TU', date(2027, 1, 5))
    bins = replace(a_template(), schedule=tuesdays, due_rule=SameDay(), on_completed=(again,))
    attached.database.add_template(bins)
    return replace(attached, clock=clock)


@pytest.fixture
def chores(dav: httpx2.Client) -> str:
    return make_calendar(dav, 'chores')


@pytest.fixture
def errands(dav: httpx2.Client) -> str:
    return make_calendar(dav, 'errands')


@asynccontextmanager
async def _serving(context: Context, account: CalDavAccount) -> AsyncGenerator[httpx2.AsyncClient]:
    async with asyncio.timeout(LIMIT), open_store(account_config(account), TIMEZONE) as store:
        async with serving_tasks(context, store) as (calcify, _):
            yield calcify


def _put_bin(dav: httpx2.Client, chores: str, *lines: str) -> str:
    """The URL of the open instance ``bin``."""
    url = f'{chores}bin.ics'
    put_task(dav, url, 'bin', 'DUE:20270119T090000Z', 'X-CALCIFY-TEMPLATE:bins', *lines)
    return url


def test_a_skip_cancels_the_object_and_writes_the_next_instance(
    context: Context, caldav_server: CalDavAccount, dav: httpx2.Client, chores: str, errands: str
):
    url = _put_bin(dav, chores, 'X-OTHER:kept', *ALARM)

    async def run():
        async with _serving(context, caldav_server) as calcify:
            response = await calcify.post(SKIP)

            assert response.status_code == 200, response.text
            assert response.json()['etag'] == etag(dav, url)
            lines = object_lines(dav, url)
            assert {'STATUS:CANCELLED', 'X-OTHER:kept', *ALARM} <= set(lines)
            ((_, made),) = objects_by_uid(dav, errands).items()
            assert {'X-CALCIFY-PREV:bin', 'X-CALCIFY-TEMPLATE:bins'} <= set(object_lines(dav, made))
            assert response.json()['next']['etag'] == etag(dav, made)

    asyncio.run(run())


def test_a_skip_can_be_taken_back_again_and_again(
    context: Context, caldav_server: CalDavAccount, dav: httpx2.Client, chores: str, errands: str
):
    url = _put_bin(dav, chores)

    async def run():
        async with _serving(context, caldav_server) as calcify:
            made: list[str] = []
            for _ in range(2):
                skipped = await calcify.post(SKIP)
                assert skipped.status_code == 200, skipped.text
                (uid,) = objects_by_uid(dav, errands)
                made.append(uid)

                response = await calcify.post(UNSKIP, headers={'If-Match': skipped.json()['etag']})

                assert response.status_code == 200, response.text
                assert response.json()['etag'] == etag(dav, url)
                assert 'STATUS:NEEDS-ACTION' in object_lines(dav, url)
                assert objects_by_uid(dav, errands) == {}
            assert made[0] == made[1]

    asyncio.run(run())


def test_a_completion_the_copy_has_not_seen_leaves_that_task_alone(
    context: Context, caldav_server: CalDavAccount, dav: httpx2.Client, chores: str, errands: str
):
    async def run():
        url = _put_bin(dav, chores)
        async with _serving(context, caldav_server) as calcify:
            _ = _put_bin(dav, chores, 'STATUS:COMPLETED', 'COMPLETED:20261201T090000Z')

            response = await calcify.post(SKIP)

            assert response.status_code == 409, response.text
            assert objects_by_uid(dav, chores).keys() == {'bin'}
            assert 'STATUS:COMPLETED' in object_lines(dav, url)
            assert objects_by_uid(dav, errands) == {}

    asyncio.run(run())
