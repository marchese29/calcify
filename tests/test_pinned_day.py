"""The pinned day [testing.today], and the sample household that the browser tests load on it."""

import asyncio
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx2
import pytest
from starlette.datastructures import State

from calcify.api import Context
from calcify.api.history import finished_since
from calcify.app import app
from calcify.clock import pinned_clock
from calcify.config import load_config
from calcify.db import Database
from calcify.model.changes import TemplateUpdated
from calcify.model.config import Config
from calcify.model.tasks import Task, TaskState
from calcify.model.templates import NoSchedule, Template
from calcify.state import load_state
from calcify.store import open_store
from tests.support.account import TIMEZONE
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import make_calendar
from tests.support.calcify_config import write_config
from tests.support.clock import Clock
from tests.support.household import DAN, LIST_ID, TEELA, load_household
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


@dataclass(frozen=True)
class _Loaded:
    tasks: Sequence[Task]
    chores: Sequence[Template]


@pytest.fixture
def loaded(
    tmp_path: Path, caldav_server: CalDavAccount, dav: httpx2.Client, monkeypatch: pytest.MonkeyPatch
) -> _Loaded:
    """What is stored once the sample household has been loaded on ``TODAY``."""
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

    config = load_config(path)
    with closing(Database(config.database)) as database:
        chores = database.templates()
    return _Loaded(asyncio.run(_tasks(config)), chores)


def test_the_household_is_dated_from_the_pinned_day(loaded: _Loaded):
    def day(days: int) -> date:
        return TODAY + timedelta(days=days)

    assert {
        task.summary: (task.due, task.state, task.assignee, task.blocked_reason, task.one_time)
        for task in loaded.tasks
        if task.is_open
    } == {
        'Water the plants': (day(-2), None, None, None, False),
        'Take out trash and recycling': (day(0), None, DAN.sub, None, False),
        'Clean the litter box': (day(0), TaskState.IN_PROGRESS, TEELA.sub, None, False),
        'Replace HVAC filter': (day(1), TaskState.BLOCKED, None, 'Filter is on order', False),
        'Vacuum the living room': (day(2), None, DAN.sub, None, False),
        'Wash the bedding': (day(4), None, TEELA.sub, None, False),
        'Change the water filter': (day(5), None, DAN.sub, None, False),
        'Clean the gutters': (day(6), None, None, None, True),
        'Fix the garden gate': (None, None, TEELA.sub, None, False),
    }


def test_the_households_finished_tasks_have_the_boards_times_newest_first(loaded: _Loaded):
    def at(hour: int, minute: int) -> datetime:
        return datetime(TODAY.year, TODAY.month, TODAY.day, hour, minute, tzinfo=TIMEZONE)

    finished = finished_since(loaded.tasks, at(0, 0), None)

    assert [(task.summary, task.completed) for task in finished] == [
        ('Empty the dishwasher', at(9, 40)),
        ('Feed the cat', at(8, 5)),
    ]


@pytest.mark.usefixtures('loaded')
def test_an_edit_is_timed_by_the_clock_that_times_a_new_task():
    async def run():
        async with app.router.lifespan_context(app):
            context: Context = app.state.context
            async with context.templates.subscribe() as subscription:
                chore = subscription.templates[0]
                _ = await context.templates.change(chore.id, lambda held: held, change_open_instances=False)
                change = await anext(subscription.changes)
            created = (await context.writer.create(Task(LIST_ID, 'timed', '', 'timed'))).created

        assert isinstance(change, TemplateUpdated)
        assert created is not None
        assert change.at.astimezone(TIMEZONE).date() == TODAY
        # `CREATED` is whole seconds
        assert change.at.replace(microsecond=0) <= created

    asyncio.run(run())


def test_the_households_chores_are_running_on_demand_or_not_running(loaded: _Loaded):
    open_tasks = [task for task in loaded.tasks if task.is_open]
    in_chain = {task.template_id for task in open_tasks if not task.one_time}
    with_open_task = {task.template_id for task in open_tasks}
    running = {chore.summary for chore in loaded.chores if chore.id in in_chain}
    on_demand = {
        chore.summary
        for chore in loaded.chores
        if isinstance(chore.schedule, NoSchedule) and chore.id not in with_open_task
    }
    not_running = {
        chore.summary
        for chore in loaded.chores
        if not isinstance(chore.schedule, NoSchedule) and chore.id not in in_chain
    }

    assert running == {
        'Water the plants',
        'Take out trash and recycling',
        'Clean the litter box',
        'Replace HVAC filter',
    }
    assert on_demand == {'Deep clean the fridge', 'Descale the kettle'}
    assert not_running == {'Clean the gutters', 'Winterize the sprinklers'}

    ids = {chore.summary: chore.id for chore in loaded.chores}
    one_offs = ('Vacuum the living room', 'Wash the bedding', 'Change the water filter', 'Fix the garden gate')
    assert {task.summary: task.template_id for task in open_tasks} == {
        **{summary: ids[summary] for summary in running | {'Clean the gutters'}},
        **dict.fromkeys(one_offs),
    }
