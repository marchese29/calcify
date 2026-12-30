"""What the tests of the reactor share: fakes of what it is given, and a world to run it in."""

import asyncio
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import count

import pytest

from calcify.model.ports import StoreError, Subscription
from calcify.model.tasks import Member, Task, TaskStatus, TaskUid, TemplateId
from calcify.model.templates import Action, CreateAction, NoAssignee, NoSchedule, ScheduleDue, Template
from calcify.reactor import Completion, Reactor, Write
from calcify.state import State, load_state
from tests.state.helpers import CHORES, WatchedStore

NOON = datetime(2026, 12, 30, 12, tzinfo=UTC)
EARLIER = NOON - timedelta(hours=1)
A_DAY_LATER = NOON + timedelta(days=1)
"""A clock well after the checkpoint and the completions that a reactor catches up on."""
BEGAN = NOON + timedelta(hours=2, microseconds=750_000)
"""When a sync pass begins, unless a test says otherwise."""
SAVED = BEGAN.replace(microsecond=0)
LIMIT = 10
"""Seconds to wait for something that should happen. Generous, so that a slow machine can't fail a test."""

BARRIER = 'barrier'
_barriers = count()


def action(name: str) -> CreateAction:
    """An action that the fake tells apart by ``name``."""
    return CreateAction(name, ScheduleDue(), None, NoAssignee())


def template(template_id: TemplateId, *actions: str) -> Template:
    return Template(
        id=template_id,
        summary=template_id,
        description=None,
        priority=0,
        categories=(),
        alarm=None,
        list_id=CHORES.id,
        schedule=NoSchedule(),
        on_completed=tuple(action(name) for name in actions),
        apply_edits_to_open_instances=False,
    )


class FakeDefinitions:
    def __init__(self):
        self.templates: dict[TemplateId, Template] = {}
        self.unreadable: set[TemplateId] = set()
        self.household: tuple[Member, ...] = ()
        self.add(template(BARRIER, BARRIER))

    def add(self, added: Template):
        self.templates[added.id] = added

    async def template(self, template_id: TemplateId) -> Template | None:
        if template_id in self.unreadable:
            raise RuntimeError('the database is broken')
        return self.templates.get(template_id)

    async def members(self) -> tuple[Member, ...]:
        return self.household


class FakeCheckpoint:
    def __init__(self, at: datetime | None):
        self.at = at
        self.saves: list[datetime] = []
        self.unloadable = False
        self.unsavable = False

    async def load(self) -> datetime | None:
        if self.unloadable:
            raise RuntimeError('the database is broken')
        return self.at

    async def save(self, at: datetime):
        if self.unsavable:
            raise RuntimeError('the disk is full')
        self.at = at
        self.saves.append(at)


class FakeActions:
    """Each action gives one write, named after it, unless ``gives`` says otherwise."""

    def __init__(self):
        self.asked: list[tuple[int, Action, Completion]] = []
        self.log: list[str] = []
        """``ask name`` for each action asked, and ``try name`` for each call of a write, in order."""
        self.times: list[datetime] = []
        """The time the trigger counts as completed at, for each call of a write."""
        self.gives: dict[str, tuple[str, ...]] = {}
        self.broken: set[str] = set()
        """The actions that raise when asked."""
        self.failing: set[str] = set()
        """The writes that raise ``StoreError``."""
        self.held: set[str] = set()
        """The writes that don't return until ``release``."""
        self.writing = asyncio.Event()
        """Set when a held write is called."""
        self.release = asyncio.Event()
        self.barriers: set[TaskUid] = set()
        """The barrier instances whose trigger ran."""
        self.barrier = asyncio.Event()

    async def writes(self, action: Action, position: int, completion: Completion) -> Sequence[Write]:
        name = action.template_id
        if name == BARRIER:
            self.barriers.add(completion.instance.uid)
            self.barrier.set()
            return ()
        self.asked.append((position, action, completion))
        self.log.append(f'ask {name}')
        if name in self.broken:
            raise RuntimeError('a bug in the action')
        return tuple(self._write(write, completion) for write in self.gives.get(name, (name,)))

    def _write(self, name: str, completion: Completion) -> Write:
        async def call():
            self.log.append(f'try {name}')
            self.times.append(completion.at)
            if name in self.held:
                self.writing.set()
                _ = await self.release.wait()
            if name in self.failing:
                raise StoreError('down')

        return Write(name, call)

    def tries(self, name: str) -> int:
        return self.log.count(f'try {name}')

    @property
    def triggered(self) -> list[TaskUid]:
        """The instance of each action asked, in order."""
        return [completion.instance.uid for _, _, completion in self.asked]


class World:
    """A local copy, another client's view of its server, and what a reactor on it is given."""

    def __init__(self, store: WatchedStore, state: State, checkpoint: datetime | None):
        self.store = store
        self.state = state
        self.definitions = FakeDefinitions()
        self.checkpoint = FakeCheckpoint(checkpoint)
        self.actions = FakeActions()
        self.now = NOON
        """The reactor's clock."""
        self.began = BEGAN
        """The local copy's clock."""
        self.subscription: Subscription | None = None
        self.subscribed = asyncio.Event()

    def start(self) -> asyncio.Task[None]:
        reactor = Reactor(
            feed=self,
            reader=self.state,
            definitions=self.definitions,
            checkpoint=self.checkpoint,
            actions=self.actions,
            now=lambda: self.now,
        )
        self.subscribed.clear()
        self.running = asyncio.create_task(reactor.run())
        return self.running

    async def wait_until_subscribed(self):
        async with asyncio.timeout(LIMIT):
            _ = await self.subscribed.wait()

    @asynccontextmanager
    async def subscribe(self) -> AsyncGenerator[Subscription]:
        async with self.state.subscribe() as subscription:
            self.subscription = subscription
            self.subscribed.set()
            yield subscription

    async def add(self, uid: str, template_id: TemplateId | None, **fields: object) -> Task:
        return await self.state.create(replace(Task(CHORES.id, uid, '', uid, template_id=template_id), **fields))

    async def change(self, uid: str, **fields: object) -> Task:
        return await self.state.change(CHORES.id, uid, lambda task: replace(task, **fields), if_match=None)

    async def complete(self, uid: str, completed: datetime | None = NOON) -> Task:
        return await self.change(uid, status=TaskStatus.COMPLETED, completed=completed)

    async def reopen(self, uid: str) -> Task:
        return await self.change(uid, status=TaskStatus.NEEDS_ACTION, completed=None)

    def held(self, uid: str) -> Task:
        return next(task for task in self.state.tasks() if task.uid == uid)

    async def settle(self):
        """Wait until the reactor has handled every change published so far."""
        uid = f'barrier-{next(_barriers)}'
        _ = await self.add(uid, BARRIER)
        _ = await self.complete(uid)
        async with asyncio.timeout(LIMIT):
            while uid not in self.actions.barriers:
                self.actions.barrier.clear()
                _ = await self.actions.barrier.wait()

    async def sync(self):
        await self.state.sync()
        await self.settle()


async def new_world(checkpoint: datetime | None = None, store: WatchedStore | None = None) -> World:
    """A world with no reactor yet, so that a test can set up what it finds on start."""
    store = store or WatchedStore()
    world: World
    state = await load_state(store, now=lambda: world.began)
    world = World(store, state, checkpoint)
    return world


@asynccontextmanager
async def started(world: World) -> AsyncGenerator[World]:
    """Run a new reactor on the world, and cancel it at the end."""
    running_reactor = world.start()
    try:
        await world.wait_until_subscribed()
        yield world
    finally:
        _ = running_reactor.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running_reactor


@asynccontextmanager
async def running(checkpoint: datetime | None = None) -> AsyncGenerator[World]:
    async with started(await new_world(checkpoint)) as world:
        yield world
