"""The wireframe boards' sample household, loaded through calcify's own API.

Every date is counted from the server's pinned day, so the cards read as on the boards whenever it is loaded.
The finished tasks are then completed on the CalDAV server, as another client would: the API stamps a completion
with the server's clock, and these have the boards' times.
"""

import asyncio
from collections.abc import Mapping
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from calcify.app import app
from calcify.config import load_config
from calcify.db import Database, Identity
from calcify.model.config import Config
from calcify.model.tasks import TaskStatus, TaskUid
from calcify.store import open_store
from tests.support.api import session_cookie
from tests.support.identity_provider import Person

DAN = Person('dan', 'Dan', 'dan')
TEELA = Person('teela', 'Teela', 'teela')
"""Each one's member id is the same as the ``sub``."""

LIST_ID = 'house'
"""The household's one task list, which the CalDAV account must have."""


def load_household(config_path: Path):
    """Load the sample household into the server that ``config_path`` sets up, which must not be running.

    ``CALCIFY_CONFIG`` must name the same file.
    """
    config = load_config(config_path)
    assert config.pinned_today is not None, 'the sample household needs a pinned day'
    with closing(Database(config.database)) as database:
        # Members are made as by a first sign-in, which the browser's later one matches by `sub`.
        signed_in = [database.sign_in(Identity(each.sub, each.name, each.preferred_username)) for each in (DAN, TEELA)]
    dan, teela = (each.member.id for each in signed_in)
    headers = session_cookie(signed_in[0].token)
    with TestClient(app, base_url=config.public_url, headers=headers) as client:
        finished = _load(_Household(client, config.pinned_today), dan, teela)
    asyncio.run(_complete(config, config.pinned_today, finished))


async def _complete(config: Config, today: date, finished: Mapping[TaskUid, time]):
    """Complete each of the ``finished`` tasks at its time of ``today``."""
    async with open_store(config.caldav, config.timezone) as store:
        for task in (await store.load(LIST_ID)).tasks:
            if (at := finished.get(task.uid)) is not None:
                completed = datetime.combine(today, at, config.timezone)
                _ = await store.update(replace(task, status=TaskStatus.COMPLETED, completed=completed))


class _Household:
    def __init__(self, client: TestClient, today: date):
        self._client = client
        self._today = today

    def _post(self, path: str, body: Mapping[str, object] | None = None) -> Any:
        response = self._client.post(path, json=body)
        assert response.is_success, f'{path} gave {response.status_code}: {response.text}'
        return response.json()

    def _day(self, days: int) -> str:
        return (self._today + timedelta(days=days)).isoformat()

    def chore(
        self,
        summary: str,
        schedule: dict[str, object],
        assignee: dict[str, object] | None = None,
        *,
        due_days: int = 0,
        repeats: bool = True,
    ) -> str:
        """A chore that is not yet running, by its id. It is due ``due_days`` after its schedule date."""
        due_rule = {'kind': 'window', 'length': f'P{due_days}D'} if due_days else {'kind': 'same_day'}
        body = {
            'summary': summary,
            'list_id': LIST_ID,
            'schedule': schedule,
            'due_rule': due_rule,
            'assignee': assignee or {'kind': 'nobody'},
            'on_completed': [{'kind': 'create'}] if repeats else [],
        }
        return self._post('/api/templates', body)['id']

    def start(self, chore: str, days: int, *, one_time: bool = False) -> dict[str, str]:
        """The chore's open task, due ``days`` from today."""
        return self._post(f'/api/templates/{chore}/instances', {'due': self._day(days), 'one_time': one_time})

    def task(self, summary: str, days: int | None, assignee: str | None = None) -> dict[str, str]:
        """A one-off task, due ``days`` from today, or with no deadline."""
        due = None if days is None else self._day(days)
        return self._post(f'/api/lists/{LIST_ID}/tasks', {'summary': summary, 'due': due, 'assignee': assignee})

    def change(self, task: dict[str, str], **fields: str):
        path = f'/api/lists/{LIST_ID}/tasks/{task["uid"]}'
        response = self._client.patch(path, json=fields, headers={'If-Match': task['etag']})
        assert response.is_success, f'{path} gave {response.status_code}: {response.text}'


def _load(household: _Household, dan: str, teela: str) -> Mapping[TaskUid, time]:
    """The household, every task still open. Returns the time of day at which each finished one was done."""

    def monthly(day: int, every: int = 1) -> dict[str, object]:
        return {'kind': 'calendar', 'pattern': f'FREQ=MONTHLY;INTERVAL={every};BYMONTHDAY={day}'}

    def fixed(member: str) -> dict[str, object]:
        return {'kind': 'fixed', 'member': member}

    def turns(*members: str) -> dict[str, object]:
        return {'kind': 'rotation', 'members': list(members)}

    # Running chores
    plants = household.chore('Water the plants', monthly(15) | {'weekend': 'before'})
    _ = household.start(plants, -2)
    trash = household.chore(
        'Take out trash and recycling', {'kind': 'calendar', 'pattern': 'FREQ=WEEKLY;BYDAY=TU'}, fixed(dan)
    )
    _ = household.start(trash, 0)
    litter = household.chore('Clean the litter box', {'kind': 'after_completion', 'interval': 'P2D'}, turns(teela, dan))
    household.change(household.start(litter, 0), state='in-progress')
    filters = household.chore('Replace HVAC filter', monthly(10, every=3), due_days=7)
    household.change(household.start(filters, 1), state='blocked', blocked_reason='Filter is on order')

    # On demand
    _ = household.chore('Deep clean the fridge', {'kind': 'none'}, turns(teela, dan), due_days=3, repeats=False)
    _ = household.chore('Descale the kettle', {'kind': 'none'}, repeats=False)

    # Not running. The gutters still have a task, from "Do one now".
    gutters = household.chore('Clean the gutters', monthly(1, every=6), due_days=14)
    _ = household.start(gutters, 6, one_time=True)
    _ = household.chore(
        'Winterize the sprinklers',
        {'kind': 'calendar', 'pattern': 'FREQ=YEARLY;BYMONTH=11;BYMONTHDAY=1'},
        due_days=14,
    )

    # One-off tasks
    _ = household.task('Vacuum the living room', 2, dan)
    _ = household.task('Wash the bedding', 4, teela)
    _ = household.task('Change the water filter', 5, dan)
    _ = household.task('Fix the garden gate', None, teela)
    cat = household.task('Feed the cat', 0, teela)
    dishwasher = household.task('Empty the dishwasher', 0, dan)
    return {cat['uid']: time(8, 5), dishwasher['uid']: time(9, 40)}
