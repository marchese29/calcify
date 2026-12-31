"""Pushing from Stalwart, from the server's objects to a subscriber's changes."""

import asyncio
from collections.abc import Callable
from functools import partial
from urllib.parse import urljoin

import pytest

from calcify.model.changes import SyncCause, TaskAdded
from calcify.sources import JmapPush, open_jmap_stream
from calcify.state import load_state
from calcify.store import open_store
from tests.support.account import TIMEZONE, account_config, put_task, warnings
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import dav_client, make_calendar, share_calendar
from tests.support.jmap import jmap_url
from tests.support.stalwart import app_password

pytestmark = pytest.mark.usefixtures('stalwart_only')

LIMIT = 60
"""Seconds for the whole exchange, to bound a failure."""


def test_writes_reach_a_subscriber_without_polling(
    caldav_server: CalDavAccount,
    new_caldav_account: Callable[[], CalDavAccount],
    caplog: pytest.LogCaptureFixture,
):
    account = app_password(caldav_server)

    async def run():
        with dav_client(caldav_server) as client, dav_client(new_caldav_account()) as other:
            shared = make_calendar(client, 'home')
            share_calendar(client, shared, other)

            async with asyncio.timeout(LIMIT), open_store(account_config(account), TIMEZONE) as store:
                state = await load_state(store)
                opening_synced = asyncio.Event()

                async def sync(cause: SyncCause):
                    await state.sync(cause)
                    opening_synced.set()

                push = JmapPush(partial(open_jmap_stream, jmap_url(account), account.username, account.password))
                async with state.subscribe() as subscription, asyncio.TaskGroup() as tasks:
                    pushing = tasks.create_task(push.run(sync))
                    _ = await opening_synced.wait()

                    for writer, uid in [(client, 'by-another-client'), (other, 'by-a-second-account')]:
                        put_task(writer, urljoin(shared, f'{uid}.ics'), uid)

                        # Each pass also publishes a ``SyncFinished``.
                        change = await anext(subscription.changes)
                        while not isinstance(change, TaskAdded):
                            change = await anext(subscription.changes)
                        assert change.task.uid == uid

                    _ = pushing.cancel()

    asyncio.run(run())
    # The source logs a warning before each reconnect, so none means both tasks were announced on the first stream.
    assert warnings(caplog) == []
