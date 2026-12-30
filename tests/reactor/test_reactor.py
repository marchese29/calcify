"""The reactor runs a completed instance's actions and catches up from its checkpoint, on a real local copy."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import count

import pytest

from calcify.model.ports import StoreError, Subscription
from calcify.model.tasks import Member, Task, TaskList, TaskStatus, TaskUid, TemplateId
from calcify.model.templates import Action, CreateAction, NoAssignee, NoSchedule, ScheduleDue, Template
from calcify.reactor import MAX_TRIES, Completion, Reactor, Write
from calcify.state import MAX_PENDING_CHANGES, State, load_state
from tests.state.helpers import CHORES, ERRANDS, WatchedStore

NOON = datetime(2026, 12, 30, 12, tzinfo=UTC)
EARLIER = NOON - timedelta(hours=1)
LATER = NOON + timedelta(hours=1)
A_DAY_LATER = NOON + timedelta(days=1)
"""A clock well after the checkpoint and the completions that a reactor catches up on."""
BEGAN = NOON + timedelta(hours=2, microseconds=750_000)
"""When a sync pass begins, unless a test says otherwise."""
SAVED = BEGAN.replace(microsecond=0)
LIMIT = 10
"""Seconds to wait for something that should happen. Generous, so that a slow machine can't fail a test."""

_BARRIER = 'barrier'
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
        self.add(template(_BARRIER, _BARRIER))

    def add(self, added: Template):
        self.templates[added.id] = added

    async def template(self, template_id: TemplateId) -> Template | None:
        if template_id in self.unreadable:
            raise RuntimeError('the database is broken')
        return self.templates.get(template_id)

    async def members(self) -> tuple[Member, ...]:
        return ()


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
        if name == _BARRIER:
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
        _ = await self.add(uid, _BARRIER)
        _ = await self.complete(uid)
        async with asyncio.timeout(LIMIT):
            while uid not in self.actions.barriers:
                self.actions.barrier.clear()
                _ = await self.actions.barrier.wait()

    async def sync(self):
        await self.state.sync()
        await self.settle()


async def new_world(checkpoint: datetime | None = None) -> World:
    """A world with no reactor yet, so that a test can set up what it finds on start."""
    store = WatchedStore()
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


def errors(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.levelno >= logging.ERROR]


@pytest.mark.parametrize('by_sync', [False, True], ids=['by a change', 'by a sync'])
def test_completing_an_instance_runs_the_actions_in_order(by_sync: bool):
    async def run():
        async with running() as world:
            world.definitions.add(template('bins', 'next', 'follow-up'))
            added = await world.add('bin', 'bins')

            if by_sync:
                _ = world.store.put(replace(added, status=TaskStatus.COMPLETED, completed=EARLIER))
                await world.state.sync()
            else:
                _ = await world.complete('bin', EARLIER)
            await world.settle()

            completion = Completion(world.held('bin'), EARLIER)
            assert world.actions.asked == [(0, action('next'), completion), (1, action('follow-up'), completion)]

    asyncio.run(run())


@pytest.mark.parametrize('fails', [False, True], ids=['writes succeed', 'writes fail'])
def test_an_action_is_asked_after_the_writes_before_it_were_tried(fails: bool):
    async def run():
        async with running() as world:
            world.definitions.add(template('bins', 'first', 'second'))
            world.actions.gives['first'] = ('one', 'two')
            world.actions.held = {'one'}
            world.actions.failing = {'one', 'two'} if fails else set()
            _ = await world.add('bin', 'bins')

            _ = await world.complete('bin')
            async with asyncio.timeout(LIMIT):
                _ = await world.actions.writing.wait()
            assert world.actions.log == ['ask first', 'try one']

            world.actions.release.set()
            await world.settle()
            assert world.actions.log == ['ask first', 'try one', 'try two', 'ask second', 'try second']

    asyncio.run(run())


@pytest.mark.parametrize('template_id', [None, 'unknown', 'idle'], ids=['one-off', 'unknown template', 'no actions'])
def test_a_completion_with_nothing_to_run(template_id: TemplateId | None, caplog: pytest.LogCaptureFixture):
    async def run():
        async with running() as world:
            world.definitions.add(template('idle'))
            _ = await world.add('task', template_id)

            _ = await world.complete('task')
            await world.settle()

            assert world.actions.asked == []

    asyncio.run(run())
    assert errors(caplog) == []


def test_other_changes_to_an_instance_ask_for_nothing():
    async def run():
        async with running() as world:
            world.definitions.add(template('bins', 'next'))

            _ = await world.add('open', 'bins')
            _ = await world.change('open', summary='edited')
            _ = await world.change('open', status=TaskStatus.CANCELLED)
            _ = await world.reopen('open')
            await world.state.delete(CHORES.id, 'open', if_match=world.held('open').etag)

            done = await world.add('done', 'bins', status=TaskStatus.COMPLETED, completed=EARLIER)
            edited = await world.change('done', summary='edited')
            assert edited != done
            _ = world.store.put(replace(edited, description='from another client'))
            await world.sync()
            world.store.remove(CHORES.id, 'done')
            await world.sync()

            assert world.actions.asked == []

    asyncio.run(run())


def test_the_template_is_read_when_the_instance_is_completed():
    async def run():
        async with running() as world:
            world.definitions.add(template('bins', 'old'))
            _ = await world.add('bin', 'bins')
            await world.settle()
            world.definitions.add(template('bins', 'new'))

            _ = await world.complete('bin')
            await world.settle()

            assert world.actions.log == ['ask new', 'try new']

    asyncio.run(run())


@pytest.mark.parametrize('deleted', [False, True], ids=['template changed', 'template deleted'])
def test_a_failed_write_is_tried_again_at_the_next_sync(deleted: bool):
    async def run():
        async with running() as world:
            world.definitions.add(template('bins', 'first', 'second'))
            world.actions.failing = {'first'}
            _ = await world.add('bin', 'bins')
            _ = await world.complete('bin')
            await world.settle()
            if deleted:
                del world.definitions.templates['bins']
            else:
                world.definitions.add(template('bins', 'other'))
            world.actions.log.clear()

            await world.sync()
            assert world.actions.log == ['try first']

            world.actions.failing.clear()
            await world.sync()
            await world.sync()
            assert world.actions.log == ['try first', 'try first']

    asyncio.run(run())


def test_a_write_that_waits_does_not_stop_another_trigger():
    async def run():
        async with running() as world:
            world.definitions.add(template('bins', 'bins-next'))
            world.definitions.add(template('plants', 'plants-next'))
            world.actions.failing = {'bins-next'}
            _ = await world.add('bin', 'bins')
            _ = await world.add('plant', 'plants')

            _ = await world.complete('bin')
            _ = await world.complete('plant')
            await world.settle()

            assert world.actions.tries('plants-next') == 1

    asyncio.run(run())


async def _reopen(world: World):
    _ = await world.reopen('bin')


async def _move_completion_time(world: World):
    _ = await world.change('bin', completed=NOON + timedelta(hours=1))


async def _delete(world: World):
    world.store.remove(CHORES.id, 'bin')


@pytest.mark.parametrize(
    'undo', [_reopen, _move_completion_time, _delete], ids=['reopened', 'completion time changed', 'deleted']
)
@pytest.mark.parametrize('completed', [NOON, None], ids=['with a time', 'without a time'])
def test_a_write_is_not_tried_again_once_its_completion_is_gone(
    undo: Callable[[World], Awaitable[None]], completed: datetime | None
):
    async def run():
        async with running() as world:
            world.definitions.add(template('bins', 'next'))
            world.actions.failing = {'next'}
            _ = await world.add('bin', 'bins')
            _ = await world.complete('bin', completed)

            await undo(world)
            await world.sync()
            await world.sync()

            assert world.actions.tries('next') == 1

    asyncio.run(run())


def test_completing_again_replaces_the_write_that_waits():
    async def run():
        async with running() as world:
            world.definitions.add(template('bins', 'first', 'second'))
            world.actions.failing = {'first'}
            _ = await world.add('bin', 'bins')
            _ = await world.complete('bin')

            _ = await world.reopen('bin')
            _ = await world.complete('bin')
            await world.settle()
            assert (world.actions.tries('first'), world.actions.tries('second')) == (2, 2)

            await world.sync()
            assert (world.actions.tries('first'), world.actions.tries('second')) == (3, 2)

    asyncio.run(run())


def test_moving_the_instance_to_another_list_keeps_its_waiting_write():
    async def run():
        async with running() as world:
            world.definitions.add(template('bins', 'next'))
            world.actions.failing = {'next'}
            _ = await world.add('bin', 'bins')
            done = await world.complete('bin')

            world.store.remove(CHORES.id, 'bin')
            _ = world.store.put(replace(done, list_id=ERRANDS.id))
            await world.sync()

            assert world.actions.tries('next') == 2

    asyncio.run(run())


def test_a_completion_without_a_time_counts_as_completed_at_the_clock_time():
    async def run():
        async with running() as world:
            world.definitions.add(template('bins', 'next'))
            world.actions.failing = {'next'}
            _ = await world.add('bin', 'bins')
            _ = await world.complete('bin', None)
            await world.settle()

            world.now = NOON + timedelta(days=1)
            await world.sync()

            assert world.actions.times == [NOON, NOON]

    asyncio.run(run())


def test_a_template_that_cannot_be_read_does_not_stop_the_next_completion(caplog: pytest.LogCaptureFixture):
    async def run():
        async with running() as world:
            world.definitions.add(template('plants', 'water'))
            world.definitions.unreadable = {'bins'}
            _ = await world.add('bin', 'bins')
            _ = await world.add('plant', 'plants')

            _ = await world.complete('bin')
            _ = await world.complete('plant')
            await world.settle()

            assert world.actions.log == ['ask water', 'try water']

    asyncio.run(run())
    assert [record.exc_info is not None for record in errors(caplog)] == [True]


def test_an_action_that_raises_does_not_stop_the_others(caplog: pytest.LogCaptureFixture):
    async def run():
        async with running() as world:
            world.definitions.add(template('bins', 'broken', 'next'))
            world.actions.broken = {'broken'}
            _ = await world.add('bin', 'bins')
            _ = await world.add('other', 'bins')

            _ = await world.complete('bin')
            _ = await world.complete('other')
            await world.settle()

            assert world.actions.log == 2 * ['ask broken', 'ask next', 'try next']

    asyncio.run(run())
    assert [record.exc_info is not None for record in errors(caplog)] == [True, True]


def test_cancelling_during_a_write_ends_the_run_and_its_subscription():
    async def run():
        async with running() as world:
            world.definitions.add(template('bins', 'next'))
            world.actions.held = {'next'}
            _ = await world.add('bin', 'bins')
            _ = await world.complete('bin')
            async with asyncio.timeout(LIMIT):
                _ = await world.actions.writing.wait()

            _ = world.running.cancel()
            async with asyncio.timeout(LIMIT):
                with pytest.raises(asyncio.CancelledError):
                    await world.running
                assert world.subscription is not None
                with pytest.raises(StopAsyncIteration):
                    _ = await anext(world.subscription.changes)

    asyncio.run(run())


def put_completed(world: World, uid: str, completed: datetime | None, list_id: str = CHORES.id):
    """Another client's instance of ``bins``, completed before the copy ever holds it."""
    task = Task(list_id, uid, '', uid, template_id='bins', status=TaskStatus.COMPLETED, completed=completed)
    _ = world.store.put(task)


async def add_completed(world: World, uid: str, completed: datetime | None = NOON):
    _ = await world.add(uid, 'bins', status=TaskStatus.COMPLETED, completed=completed)


def test_a_start_runs_what_was_completed_since_the_checkpoint_oldest_first():
    async def run():
        world = await new_world(NOON)
        world.definitions.add(template('bins', 'next'))
        await add_completed(world, 'after', LATER)
        await add_completed(world, 'at', NOON)
        await add_completed(world, 'before', NOON - timedelta(seconds=1))
        _ = await world.add('open', 'bins')
        _ = await world.add('cancelled', 'bins', status=TaskStatus.CANCELLED, completed=LATER)
        _ = await world.add('one-off', None, status=TaskStatus.COMPLETED, completed=LATER)

        world.now = A_DAY_LATER
        async with started(world):
            await world.settle()

            assert world.actions.triggered == ['at', 'after']

    asyncio.run(run())


def test_the_first_start_runs_nothing_and_saves_the_time():
    async def run():
        world = await new_world()
        world.now = NOON.replace(microsecond=700_000)
        world.definitions.add(template('bins', 'next'))
        await add_completed(world, 'before', EARLIER)
        await add_completed(world, 'after', LATER)

        async with started(world):
            await world.settle()

            assert world.actions.asked == []
            assert world.checkpoint.saves == [NOON]

    asyncio.run(run())


def test_a_completion_without_a_time_runs_nothing_when_it_is_found_completed():
    async def run():
        world = await new_world(EARLIER)
        world.definitions.add(template('bins', 'next'))
        await add_completed(world, 'held', None)

        async with started(world):
            put_completed(world, 'new', None)
            await world.sync()

            assert world.actions.asked == []

    asyncio.run(run())


def test_a_completed_instance_new_to_the_copy_runs_if_completed_since_the_checkpoint():
    async def run():
        world = await new_world(NOON)
        world.now = A_DAY_LATER
        async with started(world):
            world.definitions.add(template('bins', 'next'))

            put_completed(world, 'before', NOON - timedelta(seconds=1))
            put_completed(world, 'at', NOON)
            put_completed(world, 'after', LATER)
            await world.sync()

            assert world.actions.triggered == ['at', 'after']

    asyncio.run(run())


def test_a_list_that_appears_with_old_completed_instances_runs_nothing():
    async def run():
        async with running(NOON) as world:
            world.definitions.add(template('bins', 'next'))

            world.store.add_list(TaskList('garden', 'Garden'))
            put_completed(world, 'old', EARLIER, 'garden')
            put_completed(world, 'older', EARLIER - timedelta(days=30), 'garden')
            await world.sync()

            assert world.actions.asked == []

    asyncio.run(run())


def test_a_new_instance_is_compared_with_the_checkpoint_as_last_saved():
    async def run():
        world = await new_world(EARLIER)
        world.now = A_DAY_LATER
        async with started(world):
            world.definitions.add(template('bins', 'next'))
            await world.sync()

            put_completed(world, 'between', NOON)
            await world.sync()

            assert world.actions.asked == []

    asyncio.run(run())


def test_an_instance_completed_while_the_start_runs_triggers_is_handled_once():
    async def run():
        world = await new_world(NOON)
        world.definitions.add(template('bins', 'next'))
        world.actions.held = {'next'}
        await add_completed(world, 'found')
        _ = await world.add('during', 'bins')

        async with started(world):
            async with asyncio.timeout(LIMIT):
                _ = await world.actions.writing.wait()
            _ = await world.complete('during')
            world.actions.release.set()
            await world.settle()

            assert world.actions.triggered == ['found', 'during']

    asyncio.run(run())


def test_a_complete_pass_saves_the_time_it_began_and_another_pass_saves_nothing():
    async def run():
        async with running(NOON) as world:
            world.store.failures[ERRANDS.id] = StoreError('down')
            await world.sync()
            assert world.checkpoint.saves == []

            world.store.failures.clear()
            await world.sync()
            assert world.checkpoint.saves == [SAVED]

            world.began = BEGAN + timedelta(minutes=1)
            await world.sync()
            assert world.checkpoint.saves == [SAVED, SAVED + timedelta(minutes=1)]

    asyncio.run(run())


def test_the_checkpoint_is_saved_after_the_triggers_of_the_pass():
    async def run():
        async with running(NOON) as world:
            world.definitions.add(template('bins', 'next'))
            world.actions.held = {'next'}
            added = await world.add('bin', 'bins')

            _ = world.store.put(replace(added, status=TaskStatus.COMPLETED, completed=NOON))
            await world.state.sync()
            async with asyncio.timeout(LIMIT):
                _ = await world.actions.writing.wait()
            assert world.checkpoint.saves == []

            world.actions.release.set()
            await world.settle()
            assert world.checkpoint.saves == [SAVED]

    asyncio.run(run())


@pytest.mark.parametrize('succeeds', [True, False], ids=['until it succeeds', 'until it is given up'])
def test_nothing_is_saved_while_a_write_of_a_trigger_waits(succeeds: bool):
    async def run():
        async with running(NOON) as world:
            world.definitions.add(template('bins', 'next'))
            world.actions.failing = {'next'}
            _ = await world.add('bin', 'bins')
            _ = await world.complete('bin')

            for _ in range(MAX_TRIES - 1):
                await world.sync()
            assert world.checkpoint.saves == []

            if succeeds:
                world.actions.failing.clear()
            await world.sync()
            assert world.checkpoint.saves == [SAVED]

    asyncio.run(run())


def test_a_restart_after_a_complete_pass_asks_for_nothing():
    async def run():
        async with running(EARLIER) as world:
            world.definitions.add(template('bins', 'next'))
            _ = await world.add('bin', 'bins')
            _ = await world.complete('bin')
            await world.sync()

        world.actions = FakeActions()
        world.now = A_DAY_LATER
        async with started(world):
            await world.settle()

            assert world.actions.asked == []

    asyncio.run(run())


def test_a_restart_after_a_cancel_between_two_writes_asks_for_both_again():
    async def run():
        async with running(EARLIER) as world:
            world.definitions.add(template('bins', 'next'))
            world.actions.gives['next'] = ('one', 'two')
            world.actions.held = {'two'}
            _ = await world.add('bin', 'bins')
            _ = await world.complete('bin')
            async with asyncio.timeout(LIMIT):
                _ = await world.actions.writing.wait()

        world.actions = FakeActions()
        world.actions.gives['next'] = ('one', 'two')
        world.now = A_DAY_LATER
        async with started(world):
            await world.settle()

            assert world.actions.log == ['ask next', 'try one', 'try two']

    asyncio.run(run())


def test_after_falling_behind_the_reactor_catches_up():
    async def run():
        world = await new_world(EARLIER)
        world.now = A_DAY_LATER
        async with started(world):
            world.definitions.add(template('bins', 'first', 'second'))
            world.definitions.add(template('slow', 'held'))
            world.definitions.add(template('plants', 'water'))
            world.actions.failing = {'first'}
            world.actions.held = {'held'}
            _ = await world.add('bin', 'bins')
            _ = await world.add('slow', 'slow')
            _ = await world.add('plant', 'plants')
            _ = await world.add('noise', None)
            _ = await world.complete('bin')
            _ = await world.complete('slow')
            async with asyncio.timeout(LIMIT):
                _ = await world.actions.writing.wait()

            world.subscribed.clear()
            _ = await world.complete('plant')
            for number in range(MAX_PENDING_CHANGES):
                _ = await world.change('noise', summary=str(number))
            world.actions.release.set()
            await world.wait_until_subscribed()
            await world.settle()

            assert world.actions.tries('water') == 1
            assert (world.actions.tries('first'), world.actions.tries('second')) == (1, 1)

            _ = await world.add('later', 'plants')
            _ = await world.complete('later')
            await world.sync()

            assert world.actions.tries('water') == 2
            assert (world.actions.tries('first'), world.actions.tries('second')) == (2, 1)

    asyncio.run(run())


def test_a_trigger_that_fails_on_start_does_not_stop_the_next(caplog: pytest.LogCaptureFixture):
    async def run():
        world = await new_world(NOON)
        world.definitions.add(template('plants', 'water'))
        world.definitions.unreadable = {'bins'}
        await add_completed(world, 'bin', NOON)
        _ = await world.add('plant', 'plants', status=TaskStatus.COMPLETED, completed=LATER)

        async with started(world):
            await world.settle()

            assert world.actions.triggered == ['plant']

    asyncio.run(run())
    assert [record.exc_info is not None for record in errors(caplog)] == [True]


def test_a_save_that_fails_is_logged_and_the_next_pass_saves(caplog: pytest.LogCaptureFixture):
    async def run():
        async with running(NOON) as world:
            world.definitions.add(template('bins', 'next'))
            world.checkpoint.unsavable = True
            await world.sync()

            # The old checkpoint stays in use.
            put_completed(world, 'new', NOON)
            await world.sync()
            assert world.actions.triggered == ['new']

            world.checkpoint.unsavable = False
            await world.sync()
            assert world.checkpoint.saves == [SAVED]

    asyncio.run(run())
    logged = errors(caplog)
    assert [(record.exc_info is not None, 'checkpoint' in record.getMessage()) for record in logged] == 2 * [
        (True, True)
    ]


@pytest.mark.parametrize('failure', ['unloadable', 'unsavable'], ids=['load', 'save on the first start'])
def test_a_checkpoint_that_fails_on_start_ends_the_run(failure: str):
    async def run():
        world = await new_world()
        setattr(world.checkpoint, failure, True)

        async with asyncio.timeout(LIMIT):
            with pytest.raises(RuntimeError):
                await world.start()

    asyncio.run(run())
