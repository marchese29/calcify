"""The history route, over a local copy of a real CalDAV server."""

import asyncio

import httpx2

from calcify.api import Context
from calcify.store import open_store
from tests.support.account import TIMEZONE, account_config, put_task
from tests.support.api import serving_tasks
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import etag, make_calendar

LIMIT = 60
"""Seconds for a whole test. Generous, so that a slow server can't fail it."""


def test_a_chain_across_lists_is_returned_in_order(attached: Context, caldav_server: CalDavAccount, dav: httpx2.Client):
    chores, errands = make_calendar(dav, 'chores'), make_calendar(dav, 'errands')
    skipped, done = f'{errands}skipped.ics', f'{chores}done.ics'
    put_task(dav, f'{chores}now.ics', 'now', 'X-CALCIFY-PREV:skipped')
    put_task(dav, skipped, 'skipped', 'STATUS:CANCELLED', 'X-CALCIFY-PREV:done')
    put_task(dav, done, 'done', 'STATUS:COMPLETED', 'COMPLETED:20261201T090000Z')

    async def run():
        async with asyncio.timeout(LIMIT), open_store(account_config(caldav_server), TIMEZONE) as store:
            async with serving_tasks(attached, store) as (calcify, _):
                response = await calcify.get('/api/lists/chores/tasks/now/history')

                assert response.status_code == 200
                listed = [(each['list_id'], each['uid'], each['status'], each['etag']) for each in response.json()]
                assert listed == [
                    ('errands', 'skipped', 'CANCELLED', etag(dav, skipped)),
                    ('chores', 'done', 'COMPLETED', etag(dav, done)),
                ]

    asyncio.run(run())
