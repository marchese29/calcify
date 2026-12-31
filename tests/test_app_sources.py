"""The change sources that calcify builds, run on a real local copy and reactor. All on a virtual clock."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import replace
from datetime import timedelta
from functools import partial

import pytest

import calcify.app
from calcify.model.changes import TaskAdded
from calcify.model.config import CalDavConfig
from calcify.model.ports import DeltaSync, FullSync, StoreError, SyncToken
from calcify.model.tasks import ListId, Task, TaskStatus
from calcify.model.templates import Template
from calcify.sources import ChangeSource, Polling
from calcify.sources.jmap_stream import EventName, JmapStreamError
from tests.reactor.helpers import (
    BEGAN,
    NOON,
    RealActions,
    RefusingStore,
    World,
    create,
    follow_ups,
    made_from,
    new_world,
    started,
)
from tests.sources.helpers import now, on_virtual_time
from tests.sources.helpers import running as running_source
from tests.state.helpers import CHORES

JMAP_URL = 'https://mail.example/.well-known/jmap'
BINS = replace(made_from('bins', create('bins')), apply_edits_to_open_instances=True)
SETTLED = 100
"""A time by which a stream that opened at the start has proved healthy."""


class FlakyStore(RefusingStore):
    """Can fail the next syncs of a list and the next creates, and then works again."""

    def __init__(self):
        super().__init__()
        self.sync_errors: dict[ListId, Exception] = {}
        """What the next sync of the list raises."""
        self.failing_creates = 0

    async def sync(self, list_id: ListId, token: SyncToken) -> FullSync | DeltaSync:
        if (error := self.sync_errors.pop(list_id, None)) is not None:
            raise error
        return await super().sync(list_id, token)

    async def create(self, task: Task) -> Task:
        if self.failing_creates:
            self.failing_creates -= 1
            self.creates.append(task.template_id)
            raise StoreError('down')
        return await super().create(task)


class Streams:
    """Stands in for ``open_jmap_stream``. A stream pings every 30 seconds, and says what the test tells it to."""

    def __init__(self):
        self.refusing = False
        self.attempts = 0
        self._events: asyncio.Queue[EventName | None] = asyncio.Queue()

    def announce(self):
        self._events.put_nowait('state')

    def end(self):
        """End the open stream, and refuse every one after it."""
        self.refusing = True
        self._events.put_nowait(None)

    @asynccontextmanager
    async def __call__(self, url: str, username: str, password: str) -> AsyncGenerator[AsyncGenerator[EventName]]:
        self.attempts += 1
        if self.refusing:
            raise JmapStreamError('connection refused')
        yield self._stream()

    async def _stream(self) -> AsyncGenerator[EventName]:
        while True:
            try:
                async with asyncio.timeout(30):
                    event = await self._events.get()
            except TimeoutError:
                yield 'ping'
                continue
            if event is None:
                return
            yield event


class Calcify:
    """The sources at work, and another client of their server."""

    def __init__(self, world: World, store: FlakyStore, streams: Streams):
        self.world = world
        self.store = store
        self.streams = streams
        self.polls: list[float] = []
        """When each poll started."""

    async def sync(self, source: ChangeSource):
        if isinstance(source, Polling):
            self.polls.append(now())
        # The copy's clock, which giving up is timed by.
        self.world.began = BEGAN + timedelta(seconds=now())
        await self.world.state.sync()

    def put(self, uid: str, **fields: object):
        """Add or change a task, as another client would."""
        held = next((task for task in self.world.state.tasks() if task.uid == uid), Task(CHORES.id, uid, '', uid))
        _ = self.store.put(replace(held, **fields))

    async def wait_until(self, at: float):
        await asyncio.sleep(at - now())


@pytest.fixture
def streams(monkeypatch: pytest.MonkeyPatch) -> Streams:
    opener = Streams()
    monkeypatch.setattr(calcify.app, 'open_jmap_stream', opener)
    return opener


@asynccontextmanager
async def running(
    streams: Streams, *, interval: int = 300, jmap_url: str | None = JMAP_URL, template: Template = BINS
) -> AsyncGenerator[Calcify]:
    """A reactor with an instance of ``template``, and the sources that calcify builds for them."""
    store = FlakyStore()
    world = await new_world(NOON, store)
    world.definitions.add(template)
    world.actions = RealActions(world)
    _ = await world.add('bin', 'bins', summary=template.summary)

    async with started(world):
        config = CalDavConfig(
            'https://dav.example/', 'household', 'secret', poll_interval_seconds=interval, jmap_url=jmap_url
        )
        app = Calcify(world, store, streams)
        sources = calcify.app.change_sources(config, world.state, world.reactor)
        async with AsyncExitStack() as stack:
            for source in sources:
                await stack.enter_async_context(running_source(source, partial(app.sync, source)))
            yield app


def test_while_all_is_well_polls_are_the_configured_interval_apart(streams: Streams):
    async def run():
        async with running(streams) as app:
            await app.wait_until(1000)

            # The first comes early, as no stream has proved healthy yet.
            assert app.polls == [45, 345, 645, 945]

    on_virtual_time(run())


@pytest.mark.parametrize(
    'error', [StoreError('down'), RuntimeError('a bug')], ids=['one list fails once', 'the pass raises once']
)
def test_a_failed_announced_sync_is_made_up_by_a_quick_poll(streams: Streams, error: Exception):
    async def run():
        async with running(streams) as app, app.world.state.subscribe() as subscription:
            await app.wait_until(SETTLED)
            app.put('new')
            app.store.sync_errors[CHORES.id] = error
            streams.announce()

            async with asyncio.timeout(45):
                while not isinstance(await anext(subscription.changes), TaskAdded):
                    pass

            await app.wait_until(800)
            assert app.polls == [45, 135, 435, 735]

    on_virtual_time(run())


@pytest.mark.parametrize('failures', [1, 2], ids=['once', 'also when tried again at the end of the pass'])
def test_a_follow_up_that_fails_in_an_announced_pass_is_created_soon(streams: Streams, failures: int):
    async def run():
        async with running(streams) as app:
            await app.wait_until(SETTLED)
            app.store.failing_creates = failures
            app.put('bin', status=TaskStatus.COMPLETED, completed=NOON)
            streams.announce()

            await app.wait_until(SETTLED + 45)

            assert list(follow_ups(app.world)) == ['bins']

    on_virtual_time(run())


def test_a_template_edit_whose_write_fails_once_is_written_soon(streams: Streams):
    async def run():
        async with running(streams) as app:
            await app.wait_until(SETTLED)
            app.store.down_once = {(CHORES.id, 'bin')}
            app.world.edit(replace(BINS, summary='New'))

            await app.wait_until(SETTLED + 45)

            assert app.world.held('bin').summary == 'New'

    on_virtual_time(run())


def test_a_burst_of_announced_passes_does_not_give_up_a_follow_up(streams: Streams):
    async def run():
        async with running(streams) as app:
            await app.wait_until(SETTLED)
            app.store.failing_creates = 1000
            app.put('bin', status=TaskStatus.COMPLETED, completed=NOON)
            for _ in range(12):
                streams.announce()
                await asyncio.sleep(2)
            assert app.store.failing_creates < 1000 - 10

            app.store.failing_creates = 0
            await asyncio.sleep(45)

            assert list(follow_ups(app.world)) == ['bins']

    on_virtual_time(run())


@pytest.mark.parametrize('interval, apart', [(300, 45), (20, 20)])
def test_with_every_stream_refused_polls_are_quick(streams: Streams, interval: int, apart: int):
    streams.refusing = True

    async def run():
        async with running(streams, interval=interval) as app:
            await app.wait_until(10 * apart + 1)

            assert app.polls == [apart * number for number in range(1, 11)]

    on_virtual_time(run())


def test_polls_are_quick_again_once_the_healthy_stream_ends(streams: Streams):
    async def run():
        async with running(streams) as app:
            await app.wait_until(400)
            streams.end()

            await app.wait_until(600)

            assert app.polls == [45, 345, 435, 480, 525, 570]

    on_virtual_time(run())


@pytest.mark.parametrize('failure', ['a pass fails', 'a step waits'])
def test_without_jmap_url_polls_stay_at_the_interval(streams: Streams, failure: str):
    async def run():
        async with running(streams, interval=100, jmap_url=None) as app:
            if failure == 'a pass fails':
                app.store.failures[CHORES.id] = StoreError('down')
            else:
                app.store.failing_creates = 1000
                app.put('bin', status=TaskStatus.COMPLETED, completed=NOON)

            await app.wait_until(350)

            assert app.polls == [100, 200, 300]
            assert app.world.reactor.step_waits == (failure == 'a step waits')
            assert app.world.state.last_pass_complete == (failure == 'a step waits')
            assert streams.attempts == 0

    on_virtual_time(run())
