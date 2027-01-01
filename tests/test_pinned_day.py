"""The pinned day [testing.today], and the sample household that the browser tests load on it."""

import asyncio
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx2
import pytest
from starlette.datastructures import State

from calcify.app import app
from calcify.clock import pinned_clock
from calcify.config import load_config
from calcify.model.config import Config
from calcify.model.tasks import Task, TaskState
from calcify.state import load_state
from calcify.store import open_store
from tests.support.account import TIMEZONE
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import make_calendar
from tests.support.calcify_config import write_config
from tests.support.clock import Clock
from tests.support.household import LIST_ID, load_household
from tests.support.identity_provider import IdentityProvider

TODAY = date(2030, 5, 6)
"""Far from any day the test could run on."""


def test_the_pinned_clock_starts_at_noon_of_the_day_and_runs_on():
    elapsed = Clock()
    elapsed.now = 0.0
    clock = pinned_clock(TODAY, TIMEZONE, elapsed=elapsed)
    noon = datetime(2030, 5, 6, 12, tzinfo=TIMEZONE).timestamp()

    assert clock() == noon

    elapsed.now = 90.0

    assert clock() == noon + 90


async def _tasks(config: Config) -> Sequence[Task]:
    async with open_store(config.caldav, config.timezone) as store:
        return tuple((await load_state(store)).tasks())


def test_the_household_is_dated_from_the_pinned_day(
    tmp_path: Path, caldav_server: CalDavAccount, dav: httpx2.Client, monkeypatch: pytest.MonkeyPatch
):
    _ = make_calendar(dav, LIST_ID)
    path = tmp_path / 'calcify.toml'
    # Nothing signs in through the provider, so none listens.
    write_config(
        path,
        database=tmp_path / 'calcify.db',
        public_url='http://127.0.0.1:1',
        caldav=caldav_server,
        identity_provider=IdentityProvider('http://127.0.0.1:1'),
        poll_interval_seconds=45,
        today=TODAY,
    )
    monkeypatch.setenv('CALCIFY_CONFIG', str(path))
    monkeypatch.setattr(app, 'state', State())

    load_household(path)

    tasks = asyncio.run(_tasks(load_config(path)))

    def day(days: int) -> date:
        return TODAY + timedelta(days=days)

    assert {task.summary: (task.due, task.state) for task in tasks if task.is_open} == {
        'Water the plants': (day(-2), None),
        'Take out trash and recycling': (day(0), None),
        'Clean the litter box': (day(0), TaskState.IN_PROGRESS),
        'Replace HVAC filter': (day(1), TaskState.BLOCKED),
        'Vacuum the living room': (day(2), None),
        'Wash the bedding': (day(4), None),
        'Change the water filter': (day(5), None),
        'Clean the gutters': (day(6), None),
        'Fix the garden gate': (None, None),
    }
    done = {task.summary: task.completed.astimezone(TIMEZONE).date() for task in tasks if task.completed}
    assert done == {'Feed the cat': TODAY, 'Empty the dishwasher': TODAY}
