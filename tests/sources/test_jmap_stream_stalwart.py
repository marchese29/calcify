"""Reading Stalwart's JMAP event stream with an app password."""

import asyncio
from collections.abc import Callable

import pytest

from calcify.sources.jmap_stream import JmapStreamError, open_jmap_stream
from tests.support.account import put_task
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import dav_client, make_calendar
from tests.support.jmap import jmap_url
from tests.support.stalwart import app_password

pytestmark = pytest.mark.usefixtures('stalwart_only')

LIMIT = 30
"""Seconds, to bound a failure."""


async def announced_after(account: CalDavAccount, write: Callable[[], object]):
    """Open the stream, `write`, and wait for a `state` event."""
    async with asyncio.timeout(LIMIT):
        async with open_jmap_stream(jmap_url(account), account.username, account.password) as events:
            _ = write()
            async for event in events:
                if event == 'state':
                    return
    pytest.fail('the stream ended without a state event')


def test_an_app_password_is_told_of_a_new_task_and_a_new_list(caldav_server: CalDavAccount):
    account = app_password(caldav_server)

    with dav_client(account) as client:
        chores = make_calendar(client, 'chores')

        def write_task():
            put_task(client, f'{chores}added.ics', 'added')

        def make_list():
            _ = make_calendar(client, 'garden')

        asyncio.run(announced_after(account, write_task))
        asyncio.run(announced_after(account, make_list))


def test_a_wrong_password_raises(caldav_server: CalDavAccount):
    account = app_password(caldav_server)

    async def run():
        async with open_jmap_stream(jmap_url(account), account.username, 'wrong'):
            pass

    with pytest.raises(JmapStreamError, match='gave 401'):
        asyncio.run(run())
