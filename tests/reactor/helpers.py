"""What the tests of the reactor share: fakes of what it is given, and a world to run it in."""

import asyncio
from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from itertools import count
from zoneinfo import ZoneInfo

import pytest

from calcify.api.template_catalog import MAX_PENDING_TEMPLATE_CHANGES
from calcify.model.changes import TemplateChange, TemplateStarted, TemplateUpdated
from calcify.model.kept_etags import KeptETags
from calcify.model.ports import StoreError, Subscription, TemplateSubscription
from calcify.model.tasks import ListId, Member, Task, TaskStatus, TaskUid, TemplateId
from calcify.model.templates import (
    Action,
    ActionDue,
    CalendarSchedule,
    CreateAction,
    DueRule,
    InstanceChanges,
    NoAssignee,
    NoDeadline,
    NoSchedule,
    Schedule,
    ScheduleDue,
    Template,
)
from calcify.reactor import Completion, Reactor, Rewrite, TaskActions, Write
from calcify.state import State, load_state
from calcify.subscriber import Changes
from tests.state.helpers import CHORES, WatchedStore
from tests.support.account import TIMEZONE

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

HOUSEHOLD = (Member('a', 'A'), Member('b', 'B'), Member('c', 'C'))
RENAME = InstanceChanges(summary='New')
BIN_FIRST = '39f43bb4-78c0-5d2b-a208-d9bff3946c23'
"""The UID that action 0 gives for task ``bin`` completed at ``NOON``."""


def action(name: str) -> CreateAction:
    """An action that the fake tells apart by ``name``."""
    return CreateAction(name, ScheduleDue(), None)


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
        due_rule=NoDeadline(),
        assignee=NoAssignee(),
        on_completed=tuple(action(name) for name in actions),
    )


class FakeDefinitions:
    """The templates and members the reactor reads, and ``FirstDates`` over the templates."""

    def __init__(self, feed: FakeTemplates):
        self.templates: dict[TemplateId, Template] = {}
        self.unreadable: set[TemplateId] = set()
        self.household: tuple[Member, ...] = ()
        self.started: list[Template] = []
        """Each template given its first date, as it then was."""
        self.before_first_date: Callable[[], None] | None = None
        """Run once, before the next first date is saved."""
        self._feed = feed
        self.add(template(BARRIER, BARRIER))

    def add(self, added: Template):
        self.templates[added.id] = added

    async def template(self, template_id: TemplateId) -> Template | None:
        if template_id in self.unreadable:
            raise RuntimeError('the database is broken')
        return self.templates.get(template_id)

    async def members(self) -> tuple[Member, ...]:
        return self.household

    async def set_first_date(self, template: Template, starts: date) -> Template | None:
        if (edit := self.before_first_date) is not None:
            self.before_first_date = None
            edit()
        held = self.templates.get(template.id)
        if held is None or not isinstance(held.schedule, CalendarSchedule) or held.schedule != template.schedule:
            return held
        dated = replace(held, schedule=replace(held.schedule, starts=starts))
        self.add(dated)
        self.started.append(dated)
        self._feed.tell(TemplateStarted(dated))
        return dated


class FakeTemplates:
    """A ``TemplateFeed`` that tells what it is told to, with the catalog's limit on what waits."""

    def __init__(self):
        self.subscribers: set[Changes[TemplateChange]] = set()
        self.subscribed = asyncio.Event()
        """Set at each subscription."""
        self.unsubscribable = False

    @asynccontextmanager
    async def subscribe(self) -> AsyncGenerator[TemplateSubscription]:
        if self.unsubscribable:
            raise RuntimeError('the templates cannot be read')
        pending = Changes[TemplateChange](MAX_PENDING_TEMPLATE_CHANGES)
        self.subscribers.add(pending)
        self.subscribed.set()
        try:
            yield TemplateSubscription((), pending)
        finally:
            self.subscribers.remove(pending)
            pending.end()

    def tell(self, change: TemplateChange):
        for pending in self.subscribers:
            pending.put(change)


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
    """Each action gives one write, named after it, unless ``gives`` says otherwise. An edit gives none."""

    def __init__(self):
        self.asked: list[tuple[int, Action, Completion]] = []
        self.log: list[str] = []
        """``ask name`` for each action asked, and ``try name`` for each call of a write, in order."""
        self.times: list[datetime] = []
        """The time the trigger counts as completed at, for each call of a write."""
        self.gives: dict[str, tuple[str, ...]] = {}
        self.broken: set[str] = set()
        """The actions that raise when asked, and the templates whose edits do."""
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
        self.edit_barriers: set[str] = set()
        """The titles of the barrier edits that were handled."""

    async def rewrites(self, edit: TemplateUpdated, waiting: Sequence[Rewrite]) -> Sequence[Write]:
        if edit.after.id == BARRIER:
            self.edit_barriers.add(edit.after.summary)
            self.barrier.set()
        elif edit.after.id in self.broken:
            raise RuntimeError('a bug in the edit')
        return ()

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

    def deletes(self, instance: Task) -> Sequence[Write]:
        return ()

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
        self.templates = FakeTemplates()
        self.definitions = FakeDefinitions(self.templates)
        self.checkpoint = FakeCheckpoint(checkpoint)
        self.actions = FakeActions()
        self.kept_etags = KeptETags()
        """What ``task_actions`` is given."""
        self.now = NOON
        """The reactor's clock."""
        self.began = BEGAN
        """The local copy's clock."""
        self.subscription: Subscription | None = None
        self.subscribed = asyncio.Event()

    def start(self) -> asyncio.Task[None]:
        self.reactor = Reactor(
            feed=self,
            templates=self.templates,
            reader=self.state,
            definitions=self.definitions,
            checkpoint=self.checkpoint,
            actions=self.actions,
            now=lambda: self.now,
        )
        self.subscribed.clear()
        self.running = asyncio.create_task(self.reactor.run())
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

    def edit(self, after: Template, *, change_open_instances: bool = True):
        """Save ``after``, and tell the edit."""
        before = self.definitions.templates[after.id]
        self.definitions.add(after)
        self.templates.tell(TemplateUpdated(before, after, self.now, change_open_instances))

    async def settle(self):
        """Wait until the reactor has handled every edit and change published so far."""
        uid = f'barrier-{next(_barriers)}'
        barrier = self.definitions.templates[BARRIER]
        renamed = replace(barrier, summary=uid)
        self.templates.tell(TemplateUpdated(barrier, renamed, self.now, change_open_instances=False))
        async with asyncio.timeout(LIMIT):
            while uid not in self.actions.edit_barriers:
                self.actions.barrier.clear()
                _ = await self.actions.barrier.wait()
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


def create(template_id: TemplateId, *, due: ActionDue | None = None, list_id: str | None = None) -> CreateAction:
    return CreateAction(template_id, due or ScheduleDue(), list_id)


def made_from(
    template_id: TemplateId, *actions: Action, schedule: Schedule | None = None, due_rule: DueRule | None = None
) -> Template:
    return replace(
        template(template_id),
        on_completed=actions,
        schedule=schedule or NoSchedule(),
        due_rule=due_rule or NoDeadline(),
    )


class RefusingStore(WatchedStore):
    """Treats the create of an instance by what its template is, and its update and delete by their UID."""

    def __init__(self):
        super().__init__()
        self.refusals: dict[TemplateId, Exception] = {}
        """What the create raises, with nothing stored."""
        self.lost: set[TemplateId] = set()
        """The task is stored, and the answer to the first create is lost."""
        self.stuck: set[TemplateId] = set()
        """The create doesn't reach the server until ``let_go`` is set."""
        self.held: set[TaskUid] = set()
        """The update doesn't reach the server until ``let_go`` is set."""
        self.reached = asyncio.Event()
        """Set when a stuck create or a held update is called."""
        self.let_go = asyncio.Event()
        self.creates: list[TemplateId | None] = []
        """The template of the task of every ``create`` call."""
        self.down: set[TaskUid] = set()
        """The update raises ``StoreError``, with nothing stored."""
        self.lost_updates: set[TaskUid] = set()
        """The task is stored, and the answer to the first update is lost."""
        self.down_once: set[tuple[ListId, TaskUid]] = set()
        """As ``down``, for the next update of the task in that list only."""
        self.down_deletes: set[TaskUid] = set()
        """The delete raises ``StoreError``, with nothing deleted."""
        self.lost_deletes: set[TaskUid] = set()
        """The task is deleted, and the answer to the first delete is lost."""
        self.updates: list[TaskUid] = []
        """The task of every ``update`` call."""
        self.deletes: list[TaskUid] = []
        """The task of every ``delete`` call."""

    async def update(self, task: Task) -> Task:
        self.updates.append(task.uid)
        if task.uid in self.held:
            self.reached.set()
            _ = await self.let_go.wait()
        if task.uid in self.down or (task.list_id, task.uid) in self.down_once:
            self.down_once.discard((task.list_id, task.uid))
            self.writes.append('update')
            raise StoreError('down')
        stored = await super().update(task)
        if task.uid in self.lost_updates:
            self.lost_updates.remove(task.uid)
            raise StoreError('the answer was lost')
        return stored

    async def delete(self, task: Task):
        self.deletes.append(task.uid)
        if task.uid in self.down_deletes:
            self.writes.append('delete')
            raise StoreError('down')
        await super().delete(task)
        if task.uid in self.lost_deletes:
            self.lost_deletes.remove(task.uid)
            raise StoreError('the answer was lost')

    async def create(self, task: Task) -> Task:
        self.creates.append(task.template_id)
        if task.template_id in self.stuck:
            self.reached.set()
            _ = await self.let_go.wait()
        if task.template_id is not None and (refusal := self.refusals.get(task.template_id)) is not None:
            self.writes.append('create')
            raise refusal
        stored = await super().create(task)
        if task.template_id in self.lost:
            self.lost.remove(task.template_id)
            raise StoreError('the answer was lost')
        return stored


class RealActions(FakeActions):
    """``TaskActions``, but for the barrier that ``World.settle`` waits on."""

    def __init__(self, world: World):
        super().__init__()
        self._real = task_actions(world)

    async def writes(self, action: Action, position: int, completion: Completion) -> Sequence[Write]:
        if action.template_id == BARRIER:
            return await super().writes(action, position, completion)
        return await self._real.writes(action, position, completion)

    def deletes(self, instance: Task) -> Sequence[Write]:
        return self._real.deletes(instance)

    async def rewrites(self, edit: TemplateUpdated, waiting: Sequence[Rewrite]) -> Sequence[Write]:
        if edit.after.id == BARRIER or edit.after.id in self.broken:
            return await super().rewrites(edit, waiting)
        return await self._real.rewrites(edit, waiting)


def task_actions(world: World, timezone: ZoneInfo = TIMEZONE) -> TaskActions:
    return TaskActions(
        writer=world.state,
        reader=world.state,
        definitions=world.definitions,
        first_dates=world.definitions,
        timezone=timezone,
        now=lambda: world.now,
        kept_etags=world.kept_etags,
    )


async def real_world(*templates: Template, checkpoint: datetime | None = NOON) -> tuple[World, RefusingStore]:
    """A world whose reactor, once started, runs ``TaskActions``."""
    store = RefusingStore()
    world = await new_world(checkpoint, store)
    world.definitions.household = HOUSEHOLD
    for added in templates:
        world.definitions.add(added)
    world.actions = RealActions(world)
    return world, store


async def complete_bin(world: World, **fields: object):
    """Add an instance of ``bins``, and complete it for the running reactor."""
    _ = await world.add('bin', 'bins', **fields)
    _ = await world.complete('bin')
    await world.settle()


def follow_ups(world: World, uid: TaskUid = 'bin') -> dict[TemplateId | None, Task]:
    found = [task for task in world.state.tasks() if task.prev_uid == uid]
    by_template = {task.template_id: task for task in found}
    assert len(by_template) == len(found)
    return by_template
