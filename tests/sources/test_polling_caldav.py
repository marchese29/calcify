"""Polling a real CalDAV server, from the server's objects to a subscriber's changes."""

import asyncio

from calcify.model.changes import TaskAdded, TaskChange, TaskDeleted, TaskUpdated
from calcify.sources import Polling
from calcify.state import load_state
from calcify.store import open_store
from tests.support.account import TIMEZONE, account_config, put_task
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import dav_client, delete_object, make_calendar

LIMIT = 60
"""Seconds for the whole exchange. Generous, so that a slow server can't fail the test."""


def test_writes_by_another_client_reach_a_subscriber(caldav_server: CalDavAccount):
    async def run():
        with dav_client(caldav_server) as client:
            chores = make_calendar(client, 'chores')
            put_task(client, f'{chores}edited.ics', 'edited')
            put_task(client, f'{chores}deleted.ics', 'deleted')

            async with asyncio.timeout(LIMIT), open_store(account_config(caldav_server), TIMEZONE) as store:
                state = await load_state(store)
                async with state.subscribe() as subscription:
                    held = {task.uid: task for task in subscription.open_tasks}
                    async with asyncio.TaskGroup() as tasks:
                        polling = tasks.create_task(Polling(0.1).run(state.sync))
                        # These block the event loop, so no sync runs until all three are written.
                        put_task(client, f'{chores}added.ics', 'added')
                        put_task(client, f'{chores}edited.ics', 'edited', 'SUMMARY:Water the ferns')
                        delete_object(client, f'{chores}deleted.ics')

                        changes: list[TaskChange] = [await anext(subscription.changes) for _ in range(3)]
                        _ = polling.cancel()

                async with state.subscribe() as later:
                    now = {task.uid: task for task in later.open_tasks}

        assert now['edited'].summary == 'Water the ferns'
        assert changes[0] == TaskDeleted(held['deleted'])
        assert set(changes[1:]) == {TaskAdded(now['added']), TaskUpdated(held['edited'], now['edited'])}

    asyncio.run(run())
