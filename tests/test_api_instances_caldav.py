"""Starting a template, over a local copy of a real CalDAV server."""

import asyncio
from collections.abc import Iterator
from dataclasses import replace
from datetime import time

import httpx2
import pytest

from calcify.api import Context
from calcify.model.duration import CalendarDuration
from calcify.model.tasks import Alarm
from calcify.model.templates import AfterCompletionSchedule, Template
from calcify.store import open_store
from tests.support.account import TIMEZONE, account_config
from tests.support.api import a_template, serving_tasks
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import dav_client, etag, make_calendar, object_lines, objects_by_uid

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


def _due_at_a_time(before_due: str) -> Template:
    """A template whose instances are due at 19:30, with an alarm ``before_due``."""
    schedule = AfterCompletionSchedule(CalendarDuration.parse('P4D'), time(19, 30))
    return replace(a_template(), schedule=schedule, alarm=Alarm(CalendarDuration.parse(before_due)))


async def _start(context: Context, account: CalDavAccount, template: Template) -> httpx2.Response:
    context.database.add_template(template)
    async with asyncio.timeout(LIMIT), open_store(account_config(account), TIMEZONE) as store:
        async with serving_tasks(context, store) as (calcify, _):
            return await calcify.post(f'/api/templates/{template.id}/instances', json={})


def test_a_started_template_is_stored_on_the_server(
    attached: Context, caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    response = asyncio.run(_start(attached, caldav_server, _due_at_a_time('PT15M')))

    assert response.status_code == 201, response.text
    url = objects_by_uid(client, chores)[response.json()['uid']]
    assert response.json()['etag'] == etag(client, url)
    lines = object_lines(client, url)
    assert 'X-CALCIFY-TEMPLATE:bins' in lines
    assert any(line.startswith('DUE') for line in lines)
    assert 'BEGIN:VALARM' in lines
    assert not any(line.startswith('X-CALCIFY-PREV') for line in lines)


def test_an_alarm_too_early_to_write_is_refused(
    attached: Context, caldav_server: CalDavAccount, client: httpx2.Client, chores: str
):
    response = asyncio.run(_start(attached, caldav_server, _due_at_a_time('P800000D')))

    assert response.status_code == 422, response.text
    assert objects_by_uid(client, chores) == {}
