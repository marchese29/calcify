"""The skip route, over a local copy of an in-memory store."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from functools import partial

import httpx2
import pytest
from fastapi.testclient import TestClient

from calcify.api import Context
from calcify.api.wire import TaskRemovedEvent, TaskUpsertedEvent, change_event, wire_task
from calcify.app import app
from calcify.db import Identity, StoredCheckpoint, StoredDefinitions
from calcify.model.changes import ListRemoved, SyncCause, TaskAdded, TaskUpdated
from calcify.model.instances import next_after_skip
from calcify.model.kept_etags import KeptETags
from calcify.model.ports import Conflict, StoreError, UnwritableTask
from calcify.model.tasks import ListId, Task, TaskRemovedReason, TaskStatus
from calcify.model.templates import (
    CalendarSchedule,
    CreateAction,
    InstanceChanges,
    NoAssignee,
    RotationAssignee,
    ScheduleDue,
    UpdateAction,
)
from calcify.reactor import Reactor, TaskActions
from calcify.state import State
from tests.state.helpers import CHORES, ERRANDS, WatchedStore, pending
from tests.support.account import TIMEZONE
from tests.support.api import a_template, serving_tasks, session_cookie
from tests.support.clock import Clock

LIMIT = 10
"""Seconds to wait for what should happen at once."""

TUESDAYS = CalendarSchedule('FREQ=WEEKLY;BYDAY=TU', date(2027, 1, 5))
CREATES_ITSELF = CreateAction('bins', ScheduleDue(), 'errands', RotationAssignee(('dan', 'sam')))
BINS = replace(a_template(), schedule=TUESDAYS, on_completed=(CREATES_ITSELF,))
OTHER = a_template('plants', 'Water the plants')
T = Task(CHORES.id, 't', '', 'Bins this week', due=date(2027, 1, 19), template_id='bins', assignee='dan')


def url(list_id: ListId = CHORES.id, uid: str = T.uid) -> str:
    return f'/api/lists/{list_id}/tasks/{uid}/skip'


def as_sent(task: Task) -> object:
    return wire_task(task).model_dump(mode='json')


class SkipStore(WatchedStore):
    """A ``WatchedStore`` whose creates and deletes can fail on their own."""

    def __init__(self):
        super().__init__()
        self.create_failure: Exception | None = None
        self.delete_failure: Exception | None = None

    async def create(self, task: Task) -> Task:
        if self.create_failure is not None:
            self.writes.append('create')
            raise self.create_failure
        return await super().create(task)

    async def delete(self, task: Task):
        if self.delete_failure is not None:
            self.writes.append('delete')
            raise self.delete_failure
        await super().delete(task)

    async def held(self, list_id: ListId) -> tuple[Task, ...]:
        return (await self.load(list_id)).tasks


@dataclass
class Calcify:
    """The app, and the other ends of its local copy."""

    context: Context
    client: httpx2.AsyncClient
    state: State
    store: SkipStore
    held: Task
    """The task to skip, as the server held it when calcify started."""

    async def skip(self) -> httpx2.Response:
        return await self.client.post(url())

    async def next_instance(self) -> Task:
        """What a skip now should make of ``held``, at no ETag."""
        members = self.context.database.members()
        skipped = datetime.fromtimestamp(self.context.clock(), UTC)
        following = next_after_skip(self.held, BINS, members, skipped=skipped, timezone=TIMEZONE)
        assert following is not None
        return following

    async def only_cancelled(self) -> None:
        """The skip made one write, which cancelled the task."""
        async with self.state.subscribe() as subscription:
            response = await self.skip()

            assert response.status_code == 200, response.text
            (stored,) = await self.store.held(CHORES.id)
            assert response.json()['next'] is None
            assert stored == replace(self.held, status=TaskStatus.CANCELLED, etag=stored.etag)
            assert await self.store.held(ERRANDS.id) == ()
            assert self.store.writes == ['update']
            (change,) = await pending(subscription)
            assert isinstance(change_event(change), TaskRemovedEvent)

    async def refused(self, status: int) -> None:
        """The skip gets ``status``, the task stays open, and no subscriber is told of a change to it."""
        async with self.state.subscribe() as subscription:
            response = await self.skip()

            assert response.status_code == status, response.text
            assert await self.store.held(CHORES.id) == (self.held,)
            assert [c for c in await pending(subscription) if isinstance(c, TaskUpdated)] == []


@pytest.fixture
def context(attached: Context, clock: Clock) -> Context:
    """The members are ``dan``, who is signed in, and ``sam``. The templates are ``BINS`` and ``OTHER``."""
    _ = attached.database.sign_in(Identity('sub-1', 'Dan'))
    _ = attached.database.sign_in(Identity('sub-2', 'Sam'))
    attached.database.add_template(BINS)
    attached.database.add_template(OTHER)
    return replace(attached, clock=clock)


@pytest.fixture
def store() -> SkipStore:
    return SkipStore()


@asynccontextmanager
async def serving(context: Context, store: SkipStore, held: Task) -> AsyncGenerator[Calcify]:
    async with serving_tasks(context, store) as (client, state):
        yield Calcify(context, client, state, store, held)


type Test = Callable[[Calcify], Awaitable[None]]


@pytest.fixture
def run(context: Context, store: SkipStore) -> Callable[..., None]:
    """Runs a test on one event loop, on a calcify started while the server holds ``task``."""

    def run(test: Test, task: Task = T):
        held = store.put(task)

        async def main():
            async with serving(context, store, held) as calcify:
                await test(calcify)

        asyncio.run(main())

    return run


def test_the_task_is_cancelled_and_its_next_instance_made(run: Callable[..., None]):
    async def test(calcify: Calcify):
        following = await calcify.next_instance()

        response = await calcify.skip()

        assert response.status_code == 200
        (stored,) = await calcify.store.held(CHORES.id)
        assert stored == replace(calcify.held, status=TaskStatus.CANCELLED, etag=stored.etag)
        (made,) = await calcify.store.held(ERRANDS.id)
        assert response.json() == {'list_id': CHORES.id, 'uid': T.uid, 'etag': stored.etag, 'next': as_sent(made)}
        assert made == replace(following, etag=made.etag)
        assert (made.due, made.assignee, made.prev_uid) == (date(2027, 1, 26), 'sam', T.uid)

    run(test)


def test_a_subscriber_has_the_next_instance_and_then_the_cancelled_task(run: Callable[..., None]):
    async def test(calcify: Calcify):
        async with calcify.state.subscribe() as subscription:
            response = await calcify.skip()

            (stored,) = await calcify.store.held(CHORES.id)
            (made,) = await calcify.store.held(ERRANDS.id)
            changes = await pending(subscription)
            assert changes == [TaskAdded(made), TaskUpdated(calcify.held, stored)]
            added, removed = (change_event(change) for change in changes)
            assert isinstance(added, TaskUpsertedEvent)
            assert response.json()['next'] == added.data.model_dump(mode='json')
            assert isinstance(removed, TaskRemovedEvent)
            assert removed.data.reason == TaskRemovedReason.SKIPPED
            assert calcify.store.writes == ['create', 'update']

    run(test)


@pytest.mark.parametrize(
    'task',
    [
        replace(T, template_id=None),
        replace(T, template_id='plants'),
        replace(T, template_id='deleted'),
    ],
    ids=['one-off', 'template that does not create itself', 'deleted template'],
)
def test_a_task_with_no_next_instance_is_only_cancelled(run: Callable[..., None], task: Task):
    async def test(calcify: Calcify):
        await calcify.only_cancelled()

    run(test, task)


def test_a_template_that_creates_another_one_does_not_on_a_skip(run: Callable[..., None], context: Context):
    async def test(calcify: Calcify):
        await calcify.only_cancelled()

    context.database.replace_template(replace(OTHER, on_completed=(replace(CREATES_ITSELF, template_id='bins'),)))
    run(test, replace(T, template_id='plants'))


class SavedCheckpoint(StoredCheckpoint):
    """Tells of each save, the last thing the reactor does for a sync."""

    def __init__(self, context: Context):
        super().__init__(context.database)
        self.saved: asyncio.Queue[None] = asyncio.Queue()

    async def save(self, at: datetime):
        await super().save(at)
        self.saved.put_nowait(None)


def test_a_skip_runs_no_action_of_the_template(run: Callable[..., None], context: Context):
    elsewhere = CreateAction('plants', ScheduleDue(), 'errands', NoAssignee())
    rewrite = UpdateAction('bins', InstanceChanges(summary='Rewritten'))
    context.database.replace_template(replace(BINS, on_completed=(CREATES_ITSELF, elsewhere, rewrite)))

    async def test(calcify: Calcify):
        definitions = StoredDefinitions(context.database)
        checkpoint = SavedCheckpoint(context)
        now = partial(datetime.now, UTC)
        reactor = Reactor(
            feed=calcify.state,
            templates=context.templates,
            reader=calcify.state,
            definitions=definitions,
            checkpoint=checkpoint,
            actions=TaskActions(
                writer=calcify.state,
                reader=calcify.state,
                definitions=definitions,
                timezone=TIMEZONE,
                now=now,
                kept_etags=KeptETags(),
            ),
            now=now,
        )
        following = await calcify.next_instance()
        running = asyncio.create_task(reactor.run())
        try:
            async with asyncio.timeout(LIMIT):
                # the first save: the reactor has subscribed
                await checkpoint.saved.get()

                assert (await calcify.skip()).status_code == 200
                await calcify.state.sync()
                # the reactor has handled every change up to the end of that sync
                await checkpoint.saved.get()
        finally:
            _ = running.cancel()
            _ = await asyncio.wait((running,))

        (stored,) = await calcify.store.held(CHORES.id)
        assert stored == replace(calcify.held, status=TaskStatus.CANCELLED, etag=stored.etag)
        (made,) = await calcify.store.held(ERRANDS.id)
        assert made == replace(following, etag=made.etag)

    run(test)


@pytest.mark.parametrize('path', [url('nowhere'), url(uid='nothing'), url(ERRANDS.id)], ids=['list', 'uid', 'other'])
def test_an_unknown_task_is_not_found(run: Callable[..., None], path: str):
    async def test(calcify: Calcify):
        response = await calcify.client.post(path)

        assert response.status_code == 404
        assert calcify.store.writes == []

    run(test)


@pytest.mark.parametrize('status', [TaskStatus.COMPLETED, TaskStatus.CANCELLED])
def test_a_finished_task_cannot_be_skipped(run: Callable[..., None], status: TaskStatus):
    async def test(calcify: Calcify):
        response = await calcify.skip()

        assert response.status_code == 409
        assert calcify.store.writes == []

    run(test, replace(T, status=status))


def test_skipping_twice_makes_one_next_instance(run: Callable[..., None]):
    async def test(calcify: Calcify):
        first, second = await calcify.skip(), await calcify.skip()

        assert (first.status_code, second.status_code) == (200, 409)
        assert len(await calcify.store.held(ERRANDS.id)) == 1
        assert calcify.store.writes == ['create', 'update']

    run(test)


def test_a_next_instance_whose_list_is_not_held_is_refused(run: Callable[..., None], context: Context):
    context.database.replace_template(replace(BINS, on_completed=(replace(CREATES_ITSELF, list_id='nowhere'),)))

    async def test(calcify: Calcify):
        await calcify.refused(422)

        assert calcify.store.writes == []

    run(test)


def test_a_next_instance_due_past_the_last_year_is_refused(run: Callable[..., None]):
    async def test(calcify: Calcify):
        await calcify.refused(422)

        assert calcify.store.writes == []

    run(test, replace(T, due=date(9999, 12, 31)))


@pytest.mark.parametrize(
    ('failure', 'status'), [(UnwritableTask('no'), 422), (StoreError('down'), 502)], ids=['unwritable', 'store error']
)
def test_a_create_the_store_fails_leaves_the_task_open(run: Callable[..., None], failure: Exception, status: int):
    async def test(calcify: Calcify):
        calcify.store.create_failure = failure

        await calcify.refused(status)

        assert calcify.store.writes == ['create']

    run(test)


def test_a_cancel_refused_three_times_keeps_the_next_instance(run: Callable[..., None]):
    async def test(calcify: Calcify):
        def edit():
            _ = calcify.store.put(replace(calcify.held, summary='Theirs'))

        calcify.store.meanwhile = [edit] * 3

        refused = await calcify.skip()

        assert refused.status_code == 409
        (stored,) = await calcify.store.held(CHORES.id)
        assert stored.is_open
        (made,) = await calcify.store.held(ERRANDS.id)

        again = await calcify.skip()

        assert again.status_code == 200
        assert again.json()['next'] == as_sent(made)
        assert await calcify.store.held(ERRANDS.id) == (made,)
        assert calcify.store.writes == ['create', 'update', 'update', 'update', 'update']

    run(test)


def test_a_stale_if_match_is_ignored(run: Callable[..., None]):
    async def test(calcify: Calcify):
        response = await calcify.client.post(url(), headers={'If-Match': '"stale"'})

        assert response.status_code == 200

    run(test)


def test_skipping_needs_a_session():
    assert TestClient(app).post(url()).status_code == 401


def test_skipping_with_a_dead_session_is_refused(attached: Context, dead_token: str):
    response = TestClient(app).post(url(), headers=session_cookie(dead_token))

    assert response.status_code == 401


@pytest.mark.parametrize(
    ('list_id', 'status'),
    [(ERRANDS.id, TaskStatus.NEEDS_ACTION), (ERRANDS.id, TaskStatus.COMPLETED), (CHORES.id, TaskStatus.NEEDS_ACTION)],
    ids=['open', 'completed', 'in another list'],
)
def test_a_conflict_for_an_instance_the_server_has_is_done(
    run: Callable[..., None], list_id: ListId, status: TaskStatus
):
    async def test(calcify: Calcify):
        theirs = calcify.store.put(replace(await calcify.next_instance(), list_id=list_id, status=status))
        calcify.store.create_failure = Conflict('there already')
        lookups = calcify.store.lookups

        response = await calcify.skip()

        assert response.status_code == 200, response.text
        assert response.json()['next'] == as_sent(theirs)
        assert calcify.store.lookups == lookups + 1
        assert calcify.state.last_pass is not None and calcify.state.last_pass.cause == SyncCause.REFUSED_WRITE
        held = (*await calcify.store.held(CHORES.id), *await calcify.store.held(ERRANDS.id))
        assert [task for task in held if task.uid != T.uid] == [theirs]
        assert next(task for task in held if task.uid == T.uid).status == TaskStatus.CANCELLED
        assert calcify.store.writes == ['create', 'update']

    run(test)


def test_a_conflict_for_a_list_that_is_gone_is_refused(run: Callable[..., None]):
    async def test(calcify: Calcify):
        calcify.store.remove_list(ERRANDS.id)
        calcify.store.create_failure = Conflict('404')
        lookups = calcify.store.lookups

        async with calcify.state.subscribe() as subscription:
            response = await calcify.skip()

            assert response.status_code == 422, response.text
            assert await pending(subscription) == [ListRemoved(ERRANDS)]
        assert calcify.store.lookups == lookups + 1
        assert await calcify.store.held(CHORES.id) == (calcify.held,)

    run(test)


@pytest.mark.parametrize('reachable', [False, True], ids=['the sync fails', 'the list is there but not the instance'])
def test_a_conflict_the_sync_cannot_settle_is_a_502(run: Callable[..., None], reachable: bool):
    async def test(calcify: Calcify):
        calcify.store.create_failure = Conflict('404')
        calcify.store.reachable = reachable
        lookups = calcify.store.lookups

        async with calcify.state.subscribe() as subscription:
            response = await calcify.skip()

            assert response.status_code == 502, response.text
            assert await pending(subscription) == []
        assert calcify.store.lookups == lookups + 1
        calcify.store.reachable = True
        assert await calcify.store.held(CHORES.id) == (calcify.held,)

        calcify.store.create_failure = None
        again = await calcify.skip()

        assert again.status_code == 200
        assert len(await calcify.store.held(ERRANDS.id)) == 1
        (stored,) = await calcify.store.held(CHORES.id)
        assert stored.status == TaskStatus.CANCELLED

    run(test)


def _fail_the_update():
    raise StoreError('down')


@pytest.mark.parametrize(
    'between',
    [{}, {'summary': 'Theirs'}, {'status': TaskStatus.COMPLETED}],
    ids=['untouched', 'edited', 'completed'],
)
def test_a_skip_repeated_after_a_stop_between_its_writes_finishes(
    context: Context, store: SkipStore, between: dict[str, object]
):
    held = store.put(T)

    async def main():
        async with serving(context, store, held) as calcify:
            store.meanwhile = [_fail_the_update]
            assert (await calcify.skip()).status_code == 502
        (made,) = await store.held(ERRANDS.id)
        made = store.put(replace(made, **between))

        async with serving(context, store, held) as calcify:
            response = await calcify.skip()

        assert response.status_code == 200
        assert response.json()['next'] == as_sent(made)
        assert await store.held(ERRANDS.id) == (made,)
        (stored,) = await store.held(CHORES.id)
        assert stored.status == TaskStatus.CANCELLED

    asyncio.run(main())


def finished_elsewhere(calcify: Calcify, status: TaskStatus | None) -> tuple[Task, ...]:
    """Another client finishes the task, or deletes it for ``None``. Returns what the server then holds of it."""
    if status is None:
        calcify.store.remove(CHORES.id, T.uid)
        return ()
    return (calcify.store.put(replace(calcify.held, status=status)),)


ELSEWHERE = [
    pytest.param(TaskStatus.COMPLETED, 409, id='completed'),
    pytest.param(TaskStatus.CANCELLED, 409, id='cancelled'),
    pytest.param(None, 404, id='deleted'),
]


@pytest.mark.parametrize(('theirs', 'status'), ELSEWHERE)
def test_a_task_finished_elsewhere_takes_the_new_instance_back(
    run: Callable[..., None], theirs: TaskStatus | None, status: int
):
    async def test(calcify: Calcify):
        left = finished_elsewhere(calcify, theirs)

        response = await calcify.skip()

        assert response.status_code == status, response.text
        assert await calcify.store.held(CHORES.id) == left
        assert await calcify.store.held(ERRANDS.id) == ()
        assert calcify.store.writes == ['create', 'update', 'delete']

    run(test)


@pytest.mark.parametrize(('theirs', 'status'), ELSEWHERE)
def test_an_instance_made_before_the_call_is_not_deleted(
    run: Callable[..., None], theirs: TaskStatus | None, status: int
):
    async def test(calcify: Calcify):
        made = calcify.store.put(await calcify.next_instance())
        await calcify.state.sync()
        _ = finished_elsewhere(calcify, theirs)

        response = await calcify.skip()

        assert response.status_code == status, response.text
        assert await calcify.store.held(ERRANDS.id) == (made,)
        assert calcify.store.writes == ['update']

    run(test)


@pytest.mark.parametrize('failure', [None, StoreError('down')], ids=['refused', 'fails'])
def test_a_delete_that_does_not_work_leaves_the_instance_and_the_answer(
    run: Callable[..., None], caplog: pytest.LogCaptureFixture, failure: Exception | None
):
    caplog.set_level(logging.INFO, 'calcify')

    async def test(calcify: Calcify):
        following = await calcify.next_instance()
        _ = finished_elsewhere(calcify, TaskStatus.COMPLETED)
        calcify.store.delete_failure = failure
        if failure is None:
            # somebody changes the new instance before it is deleted
            calcify.store.meanwhile = [lambda: calcify.store.put(replace(following, summary='Theirs'))]

        response = await calcify.skip()

        assert response.status_code == 409, response.text
        assert [task.uid for task in await calcify.store.held(ERRANDS.id)] == [following.uid]
        (line,) = [record.getMessage() for record in caplog.records if record.name.startswith('calcify.')]
        assert following.uid in line
        assert following.summary not in line
        assert 'Theirs' not in line

    run(test)


def test_another_clients_title_survives_a_skip(run: Callable[..., None]):
    async def test(calcify: Calcify):
        _ = calcify.store.put(replace(calcify.held, summary='Theirs'))

        response = await calcify.skip()

        assert response.status_code == 200
        (stored,) = await calcify.store.held(CHORES.id)
        assert (stored.summary, stored.status) == ('Theirs', TaskStatus.CANCELLED)

    run(test)


@pytest.mark.parametrize('target', [ERRANDS.id, CHORES.id], ids=['into another list', 'into its own list'])
def test_two_skips_at_once_make_one_next_instance(
    run: Callable[..., None], context: Context, monkeypatch: pytest.MonkeyPatch, target: ListId
):
    context.database.replace_template(replace(BINS, on_completed=(replace(CREATES_ITSELF, list_id=target),)))

    async def test(calcify: Calcify):
        create = calcify.state.create
        asked: list[Task] = []
        asked_twice = asyncio.Event()

        async def counted(task: Task) -> Task:
            asked.append(task)
            if len(asked) == 2:
                asked_twice.set()
            # nothing is awaited before this, so the second is in the queue for the list once the event is seen
            return await create(task)

        monkeypatch.setattr(calcify.state, 'create', counted)
        calcify.store.hold_writes()
        async with asyncio.timeout(LIMIT):
            first = asyncio.create_task(calcify.skip())
            _ = await calcify.store.writing.wait()
            second = asyncio.create_task(calcify.skip())
            _ = await asked_twice.wait()
            calcify.store.release_writes()
            answers = await asyncio.gather(first, second)

        assert [answer.status_code for answer in answers] == [200, 409]
        held = {*await calcify.store.held(CHORES.id), *await calcify.store.held(ERRANDS.id)}
        assert len(held) == 2
        assert 'delete' not in calcify.store.writes

    run(test)
