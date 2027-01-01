"""The skip and unskip routes, over a local copy of an in-memory store."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from typing import Any, Literal, override

import httpx2
import pytest
from fastapi.testclient import TestClient

from calcify.api import Context
from calcify.api.wire import TaskRemovedEvent, TaskUpsertedEvent, change_event, wire_task
from calcify.app import app
from calcify.db import Identity
from calcify.model.changes import ListRemoved, SyncCause, TaskAdded, TaskDeleted, TaskUpdated, TemplateStarted
from calcify.model.instances import next_after_skip, skip_uid
from calcify.model.kept_etags import KeptETags
from calcify.model.ports import Conflict, StoreError, Subscription, UnwritableTask
from calcify.model.tasks import ETag, ListId, Task, TaskRemovedReason, TaskState, TaskStatus, TaskUid
from calcify.model.templates import (
    CalendarSchedule,
    CreateAction,
    InstanceChanges,
    RotationAssignee,
    SameDay,
    ScheduleDue,
    Template,
    UpdateAction,
    WeekendRule,
)
from calcify.state import State
from tests.state.helpers import CHORES, ERRANDS, WatchedStore, pending
from tests.support.account import TIMEZONE
from tests.support.api import a_template, serving_tasks, session_cookie
from tests.support.clock import Clock
from tests.support.reactor import reacting

LIMIT = 10
"""Seconds to wait for what should happen at once."""

TUESDAYS = CalendarSchedule('FREQ=WEEKLY;BYDAY=TU', date(2027, 1, 5))
CREATES_ITSELF = CreateAction('bins', ScheduleDue(), 'errands')
BINS = replace(
    a_template(),
    schedule=TUESDAYS,
    due_rule=SameDay(),
    assignee=RotationAssignee(('dan', 'sam')),
    on_completed=(CREATES_ITSELF,),
)
OTHER = a_template('plants', 'Water the plants')
T = Task(CHORES.id, 't', '', 'Bins this week', due=date(2027, 1, 19), template_id='bins', assignee='dan')


def url(list_id: ListId = CHORES.id, uid: str = T.uid, action: str = 'skip') -> str:
    return f'/api/lists/{list_id}/tasks/{uid}/{action}'


def as_sent(task: Task) -> object:
    return wire_task(task).model_dump(mode='json')


class SkipStore(WatchedStore):
    """A ``WatchedStore`` whose creates and deletes can fail on their own, and that can hold back one answer."""

    def __init__(self):
        super().__init__()
        self.create_failure: Exception | None = None
        self.lose_create = False
        """The next create is stored, and its answer is lost."""
        self.delete_failure: Exception | None = None
        self.undeletable: set[TaskUid] = set()
        """The delete of these raises ``StoreError``."""
        self._gates: dict[str, tuple[asyncio.Event, asyncio.Event]] = {}

    def hold_next(self, write: str) -> tuple[asyncio.Event, asyncio.Event]:
        """Holds back the answer to the next ``write``. Gives ``reached``, set once it is applied, and ``release``."""
        gate = self._gates[write] = (asyncio.Event(), asyncio.Event())
        return gate

    async def _pass_gate(self, write: str):
        if (gate := self._gates.pop(write, None)) is not None:
            reached, release = gate
            reached.set()
            _ = await release.wait()

    async def create(self, task: Task) -> Task:
        if self.create_failure is not None:
            self.writes.append('create')
            raise self.create_failure
        stored = await super().create(task)
        if self.lose_create:
            self.lose_create = False
            raise StoreError('the answer was lost')
        await self._pass_gate('create')
        return stored

    async def update(self, task: Task) -> Task:
        stored = await super().update(task)
        await self._pass_gate('update')
        return stored

    async def delete(self, task: Task):
        failure = StoreError('down') if task.uid in self.undeletable else self.delete_failure
        if failure is not None:
            self.writes.append('delete')
            raise failure
        await super().delete(task)
        await self._pass_gate('delete')

    async def held(self, list_id: ListId) -> tuple[Task, ...]:
        return (await self.load(list_id)).tasks

    async def all_held(self) -> dict[TaskUid, Task]:
        return {task.uid: task for task in (*await self.held(CHORES.id), *await self.held(ERRANDS.id))}


class WatchedLock(asyncio.Lock):
    """Tells of each time it is asked for."""

    def __init__(self):
        super().__init__()
        self.requests: asyncio.Queue[None] = asyncio.Queue()

    @override
    async def acquire(self) -> Literal[True]:
        # Nothing is awaited between the two, so once a request is seen, its call has the lock or is in the queue.
        self.requests.put_nowait(None)
        return await super().acquire()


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

    async def unskip(self, etag: ETag) -> httpx2.Response:
        return await self.client.post(url(action='unskip'), headers={'If-Match': etag})

    async def skipped(self) -> tuple[ETag, Task]:
        """Skips ``held``. Returns the ETag of the answer, and the instance the skip made."""
        response = await self.skip()
        assert response.status_code == 200, response.text
        return response.json()['etag'], (await self.store.all_held())[skip_uid(T.uid)]

    async def unskipped(self, etag: ETag) -> Task:
        """Takes the skip back. Returns the reopened task as the server holds it."""
        response = await self.unskip(etag)
        assert response.status_code == 200, response.text
        stored = (await self.store.all_held())[T.uid]
        assert response.json() == {'list_id': CHORES.id, 'uid': T.uid, 'etag': stored.etag}
        assert stored.is_open
        return stored

    async def next_instance(self) -> Task:
        """What a skip now should make of ``held``, at no ETag."""
        members = self.context.database.members()
        skipped = datetime.fromtimestamp(self.context.clock(), UTC)
        following = next_after_skip(self.held, BINS, members, (self.held,), skipped=skipped, timezone=TIMEZONE)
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
def lock() -> WatchedLock:
    return WatchedLock()


@pytest.fixture
def context(attached: Context, clock: Clock, lock: WatchedLock) -> Context:
    """The members are ``dan``, who is signed in, and ``sam``. The templates are ``BINS`` and ``OTHER``."""
    _ = attached.database.sign_in(Identity('sub-1', 'Dan'))
    _ = attached.database.sign_in(Identity('sub-2', 'Sam'))
    attached.database.add_template(BINS)
    attached.database.add_template(OTHER)
    return replace(attached, clock=clock, skipping=lock)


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


def test_a_skip_counts_the_turn_from_the_newest_instance(run: Callable[..., None]):
    async def test(calcify: Calcify):
        # newer than `T`, which has no `created`, and held by `sam`
        newer = replace(T, uid='newer', assignee='sam', created=datetime(2027, 1, 14, tzinfo=UTC))
        _ = await calcify.state.create(newer)

        _, made = await calcify.skipped()

        assert made.assignee == 'dan'

    run(test)


def test_an_unskip_gives_the_turn_back(run: Callable[..., None]):
    async def test(calcify: Calcify):
        etag, made = await calcify.skipped()
        assert made.assignee == 'sam'
        _ = await calcify.unskipped(etag)

        response = await calcify.client.post(f'/api/templates/{BINS.id}/instances', json={})

        assert response.status_code == 201, response.text
        assert (await calcify.store.all_held())[response.json()['uid']].assignee == 'sam'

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


def test_a_one_time_instance_is_skipped_and_taken_back_with_one_write_each(run: Callable[..., None]):
    async def test(calcify: Calcify):
        await calcify.only_cancelled()

        cancelled = (await calcify.store.all_held())[T.uid]
        _ = await calcify.unskipped(cancelled.etag)
        assert calcify.store.writes == ['update', 'update']

        again = await calcify.skip()

        assert (again.status_code, again.json()['next']) == (200, None)
        assert calcify.store.writes == ['update', 'update', 'update']

    run(test, replace(T, one_time=True))


def test_skipping_a_one_time_instance_leaves_the_open_instance_of_the_chore(run: Callable[..., None]):
    async def test(calcify: Calcify):
        ordinary = await calcify.state.create(replace(T, uid='ordinary', one_time=False))

        response = await calcify.skip()

        assert (response.status_code, response.json()['next']) == (200, None)
        held = await calcify.store.all_held()
        assert held.keys() == {T.uid, 'ordinary'}
        assert held['ordinary'] == ordinary

    run(test, replace(T, one_time=True))


def test_a_template_that_creates_another_one_does_not_on_a_skip(run: Callable[..., None], context: Context):
    async def test(calcify: Calcify):
        await calcify.only_cancelled()

    context.database.replace_template(replace(OTHER, on_completed=(replace(CREATES_ITSELF, template_id='bins'),)))
    run(test, replace(T, template_id='plants'))


def test_a_skip_runs_no_action_of_the_template(run: Callable[..., None], context: Context):
    elsewhere = CreateAction('plants', ScheduleDue(), 'errands')
    rewrite = UpdateAction('bins', InstanceChanges(summary='Rewritten'))
    context.database.replace_template(replace(BINS, on_completed=(CREATES_ITSELF, elsewhere, rewrite)))

    async def test(calcify: Calcify):
        following = await calcify.next_instance()
        async with reacting(context, calcify.state) as settled:
            assert (await calcify.skip()).status_code == 200
            await settled()

        (stored,) = await calcify.store.held(CHORES.id)
        assert stored == replace(calcify.held, status=TaskStatus.CANCELLED, etag=stored.etag)
        (made,) = await calcify.store.held(ERRANDS.id)
        assert made == replace(following, etag=made.etag)

    run(test)


FOURTH_SATURDAY = CalendarSchedule('FREQ=WEEKLY;INTERVAL=4;BYDAY=SA', None, weekend=WeekendRule.AFTER)
UNDATED = replace(BINS, schedule=FOURTH_SATURDAY)
# the clock is on Friday 2027-01-15, so the first date is the next day
DATED = replace(BINS, schedule=replace(FOURTH_SATURDAY, starts=date(2027, 1, 16)))


def test_a_skip_sets_the_first_date_and_an_unskip_leaves_it(run: Callable[..., None], context: Context):
    context.database.replace_template(UNDATED)

    async def test(calcify: Calcify):
        async with context.templates.subscribe() as templates:
            etag, made = await calcify.skipped()

            assert await anext(templates.changes) == TemplateStarted(DATED)
        # the first point after the due date, a Saturday that the weekend rule moves
        assert made.due == date(2027, 2, 15)

        _ = await calcify.unskipped(etag)

        assert context.database.template(BINS.id) == DATED

    run(test)


def test_a_skip_sets_the_first_date_before_it_makes_the_instance(run: Callable[..., None], context: Context):
    context.database.replace_template(UNDATED)

    async def test(calcify: Calcify):
        calcify.store.create_failure = StoreError('down')

        await calcify.refused(502)

        assert context.database.template(BINS.id) == DATED

    run(test)


@pytest.mark.parametrize(
    ('task', 'template', 'held'),
    [
        pytest.param(T, UNDATED, True, id='the next instance is held'),
        pytest.param(replace(T, one_time=True), UNDATED, False, id='a one-time task'),
        pytest.param(T, replace(UNDATED, on_completed=()), False, id='it does not create itself'),
    ],
)
def test_a_skip_that_makes_no_instance_sets_no_first_date(
    run: Callable[..., None], context: Context, task: Task, template: Template, held: bool
):
    context.database.replace_template(template)

    async def test(calcify: Calcify):
        if held:
            _ = calcify.store.put(Task(ERRANDS.id, skip_uid(T.uid), '', 'Next', template_id='bins', prev_uid=T.uid))
            await calcify.state.sync()

        assert (await calcify.skip()).status_code == 200
        assert context.database.template(BINS.id) == template

    run(test, task)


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


async def overlapping(
    calcify: Calcify,
    lock: WatchedLock,
    write: str,
    first: Coroutine[Any, Any, httpx2.Response],
    second: Coroutine[Any, Any, httpx2.Response],
) -> tuple[httpx2.Response, httpx2.Response]:
    """Sends ``second`` while the answer to the first ``write`` of ``first`` is held, and sees it wait for the lock."""
    reached, release = calcify.store.hold_next(write)
    async with asyncio.timeout(LIMIT):
        one = asyncio.create_task(first)
        _ = await reached.wait()
        while not lock.requests.empty():
            lock.requests.get_nowait()
        written = list(calcify.store.writes)
        other = asyncio.create_task(second)
        await lock.requests.get()
        assert lock.locked()
        assert calcify.store.writes == written
        release.set()
        return await one, await other


@pytest.mark.parametrize('target', [ERRANDS.id, CHORES.id], ids=['into another list', 'into its own list'])
def test_two_skips_at_once_make_one_next_instance(
    run: Callable[..., None], context: Context, lock: WatchedLock, target: ListId
):
    context.database.replace_template(replace(BINS, on_completed=(replace(CREATES_ITSELF, list_id=target),)))

    async def test(calcify: Calcify):
        answers = await overlapping(calcify, lock, 'create', calcify.skip(), calcify.skip())

        assert [answer.status_code for answer in answers] == [200, 409]
        assert len(await calcify.store.all_held()) == 2
        assert calcify.store.writes == ['create', 'update']

    run(test)


BLOCKED = replace(T, state=TaskState.BLOCKED, blocked_reason='Waiting for bags')


@pytest.mark.parametrize('reactor', [False, True], ids=['alone', 'with a reactor'])
@pytest.mark.parametrize('target', [ERRANDS.id, CHORES.id], ids=['into another list', 'into its own list'])
def test_unskip_reopens_the_task_and_deletes_the_next_instance(
    run: Callable[..., None], context: Context, target: ListId, reactor: bool
):
    context.database.replace_template(replace(BINS, on_completed=(replace(CREATES_ITSELF, list_id=target),)))

    async def check(calcify: Calcify, settled: Callable[[], Awaitable[None]] | None):
        etag, made = await calcify.skipped()
        cancelled = (await calcify.store.all_held())[T.uid]

        async with calcify.state.subscribe() as subscription:
            reopened = await calcify.unskipped(etag)
            if settled is not None:
                await settled()

            assert reopened == replace(calcify.held, etag=reopened.etag)
            assert await calcify.store.all_held() == {T.uid: reopened}
            changes = await pending(subscription)
            assert changes == [TaskUpdated(cancelled, reopened), TaskDeleted(made)]
            upserted, removed = (change_event(change) for change in changes)
            assert isinstance(upserted, TaskUpsertedEvent)
            assert isinstance(removed, TaskRemovedEvent)
            assert removed.data.reason == TaskRemovedReason.DELETED
        assert calcify.store.writes == ['create', 'update', 'update', 'delete']

    async def test(calcify: Calcify):
        if not reactor:
            await check(calcify, None)
            return
        async with reacting(context, calcify.state) as settled:
            await check(calcify, settled)

    run(test, BLOCKED)


@pytest.mark.parametrize(
    'task',
    [
        replace(T, template_id=None),
        replace(T, template_id='plants'),
        T,
        replace(T, completed=datetime(2027, 1, 18, 9, tzinfo=UTC)),
    ],
    ids=['one-off', 'template that does not create itself', 'cancelled elsewhere', 'with a COMPLETED left'],
)
def test_a_task_no_skip_of_calcifys_cancelled_is_only_reopened(run: Callable[..., None], task: Task):
    async def test(calcify: Calcify):
        stored = await calcify.unskipped(calcify.held.etag)

        assert stored == replace(calcify.held, status=TaskStatus.NEEDS_ACTION, completed=None, etag=stored.etag)
        assert calcify.store.writes == ['update']

    run(test, replace(task, status=TaskStatus.CANCELLED))


type Touch = Callable[[Calcify, Task], Awaitable[None]]


async def _call(calcify: Calcify, method: str, task: Task, action: str = '', **request: Any):
    path = f'/api/lists/{task.list_id}/tasks/{task.uid}{action}'
    response = await calcify.client.request(method, path, **request)
    assert response.status_code == 200, response.text


async def _edit(calcify: Calcify, made: Task):
    await _call(calcify, 'PATCH', made, json={'summary': 'Mine'}, headers={'If-Match': made.etag})


async def _postpone(calcify: Calcify, made: Task):
    await _call(calcify, 'POST', made, '/postpone', json={'due': '2027-02-02'})


async def _complete(calcify: Calcify, made: Task):
    await _call(calcify, 'POST', made, '/complete')


async def _skip_it(calcify: Calcify, made: Task):
    await _call(calcify, 'POST', made, '/skip')


async def _edit_elsewhere(calcify: Calcify, made: Task):
    _ = calcify.store.put(replace(made, summary='Theirs'))
    await calcify.state.sync()


async def _edit_unseen(calcify: Calcify, made: Task):
    _ = calcify.store.put(replace(made, summary='Theirs'))


async def _move(calcify: Calcify, made: Task):
    calcify.store.move(made, CHORES.id)
    await calcify.state.sync()


@pytest.mark.parametrize(
    ('touch', 'deletes'),
    [
        (_edit, 0),
        (_postpone, 0),
        (_edit_elsewhere, 0),
        # the server refuses this one
        (_edit_unseen, 1),
        (_complete, 0),
        (_skip_it, 0),
        (_move, 0),
    ],
    ids=['edited', 'postponed', 'edited elsewhere', 'edited unseen', 'completed', 'skipped', 'moved'],
)
def test_a_next_instance_somebody_changed_stays(run: Callable[..., None], touch: Touch, deletes: int):
    async def test(calcify: Calcify):
        etag, made = await calcify.skipped()
        await touch(calcify, made)
        before = await calcify.store.all_held()

        reopened = await calcify.unskipped(etag)

        assert await calcify.store.all_held() == before | {T.uid: reopened}
        assert calcify.store.writes.count('delete') == deletes

    run(test)


def test_the_next_instance_stays_after_a_restart(context: Context, store: SkipStore):
    held = store.put(T)

    async def main():
        async with serving(context, store, held) as calcify:
            etag, made = await calcify.skipped()

        async with serving(replace(context, kept_etags=KeptETags()), store, held) as calcify:
            _ = await calcify.unskipped(etag)

        assert await store.held(ERRANDS.id) == (made,)
        assert 'delete' not in store.writes

    asyncio.run(main())


def test_an_instance_whose_create_answer_was_lost_stays(run: Callable[..., None]):
    async def test(calcify: Calcify):
        calcify.store.lose_create = True
        assert (await calcify.skip()).status_code == 502
        etag, made = await calcify.skipped()

        _ = await calcify.unskipped(etag)

        assert await calcify.store.held(ERRANDS.id) == (made,)
        assert 'delete' not in calcify.store.writes

    run(test)


def test_the_next_instance_stays_when_the_template_is_gone(run: Callable[..., None], context: Context):
    async def test(calcify: Calcify):
        etag, made = await calcify.skipped()
        _ = context.database.remove_template(BINS.id)

        _ = await calcify.unskipped(etag)

        assert await calcify.store.held(ERRANDS.id) == (made,)
        assert 'delete' not in calcify.store.writes

    run(test)


def test_an_instance_a_repeated_skip_found_is_deleted(run: Callable[..., None]):
    async def test(calcify: Calcify):
        calcify.store.meanwhile = [_fail_the_update]
        assert (await calcify.skip()).status_code == 502
        etag, _ = await calcify.skipped()

        _ = await calcify.unskipped(etag)

        assert await calcify.store.held(ERRANDS.id) == ()

    run(test)


PLANTS = Task(CHORES.id, 'p', '', 'Plants', template_id='plants')


async def _renamed(subscription: Subscription, uid: TaskUid):
    """Waits until the task has the title ``Renamed``."""
    async for change in subscription.changes:
        if isinstance(change, TaskUpdated) and (change.after.uid, change.after.summary) == (uid, 'Renamed'):
            return


async def _update_by_a_completion(calcify: Calcify):
    plants = calcify.store.put(PLANTS)
    await calcify.state.sync()
    await _call(calcify, 'POST', plants, '/complete')


async def _edit_the_template(calcify: Calcify):
    response = await calcify.client.patch(f'/api/templates/{BINS.id}', json={'summary': 'Renamed'})
    assert response.status_code == 200, response.text


@pytest.mark.parametrize(
    'rename', [_update_by_a_completion, _edit_the_template], ids=['update action', 'template edit']
)
def test_an_instance_only_calcify_changed_is_deleted(
    run: Callable[..., None], context: Context, rename: Callable[[Calcify], Awaitable[None]]
):
    context.database.replace_template(replace(BINS, apply_edits_to_open_instances=True))
    update = UpdateAction('bins', InstanceChanges(summary='Renamed'))
    context.database.replace_template(replace(OTHER, on_completed=(update,)))

    async def test(calcify: Calcify):
        async with reacting(context, calcify.state):
            etag, made = await calcify.skipped()
            async with calcify.state.subscribe() as subscription:
                await rename(calcify)
                await _renamed(subscription, made.uid)

            _ = await calcify.unskipped(etag)

        assert made.uid not in await calcify.store.all_held()

    run(test)


@pytest.mark.parametrize('kept', ['edited', 'its delete waits'])
def test_a_follow_up_of_an_earlier_completion_is_left(run: Callable[..., None], context: Context, kept: str):
    async def test(calcify: Calcify):
        async with reacting(context, calcify.state) as settled:
            completed = await calcify.client.post(url(action='complete'))
            await settled()
            (follow_up,) = await calcify.store.held(ERRANDS.id)
            if kept == 'edited':
                await _edit(calcify, follow_up)
            else:
                calcify.store.undeletable = {follow_up.uid}
            headers = {'If-Match': completed.json()['etag']}
            assert (await calcify.client.post(url(action='reopen'), headers=headers)).status_code == 200
            await settled()
            assert ('delete' in calcify.store.writes) == (kept == 'its delete waits')
            (follow_up,) = await calcify.store.held(ERRANDS.id)
            etag, made = await calcify.skipped()

            _ = await calcify.unskipped(etag)
            await settled()

        assert await calcify.store.held(ERRANDS.id) == (follow_up,)
        assert made.uid not in await calcify.store.all_held()

    run(test)


type Refusal = Callable[[Calcify, ETag], Awaitable[tuple[str, dict[str, str]]]]
"""Sets up a refusal of an unskip, and gives the path and headers to send."""

UNSKIP = url(action='unskip')


def _sent(path: str = UNSKIP, if_match: ETag | None = None) -> Refusal:
    """Sends ``if_match``, or else the ETag of the skip's answer."""

    async def arrange(calcify: Calcify, etag: ETag) -> tuple[str, dict[str, str]]:
        return path, {'If-Match': if_match or etag}

    return arrange


async def _without_if_match(calcify: Calcify, etag: ETag) -> tuple[str, dict[str, str]]:
    return UNSKIP, {}


async def _while_the_store_is_down(calcify: Calcify, etag: ETag) -> tuple[str, dict[str, str]]:
    calcify.store.write_failure = StoreError('down')
    return UNSKIP, {'If-Match': etag}


def _after_theirs(status: TaskStatus, *, old_etag: bool) -> Refusal:
    async def arrange(calcify: Calcify, etag: ETag) -> tuple[str, dict[str, str]]:
        theirs = calcify.store.put(replace(calcify.held, status=status))
        await calcify.state.sync()
        return UNSKIP, {'If-Match': etag if old_etag else theirs.etag}

    return arrange


@pytest.mark.parametrize(
    ('arrange', 'status'),
    [
        (_sent(url('nowhere', action='unskip')), 404),
        (_sent(url(uid='nothing', action='unskip')), 404),
        (_sent(if_match='"stale"'), 412),
        (_after_theirs(TaskStatus.NEEDS_ACTION, old_etag=True), 412),
        (_after_theirs(TaskStatus.NEEDS_ACTION, old_etag=False), 409),
        (_after_theirs(TaskStatus.COMPLETED, old_etag=False), 409),
        (_without_if_match, 422),
        (_while_the_store_is_down, 502),
    ],
    ids=['list', 'uid', 'stale', 'stale and open', 'open', 'completed', 'no If-Match', 'store down'],
)
def test_a_refused_unskip_changes_nothing(run: Callable[..., None], arrange: Refusal, status: int):
    async def test(calcify: Calcify):
        etag, _ = await calcify.skipped()
        path, headers = await arrange(calcify, etag)
        before = await calcify.store.all_held()

        response = await calcify.client.post(path, headers=headers)

        assert response.status_code == status, response.text
        assert await calcify.store.all_held() == before
        assert 'delete' not in calcify.store.writes

    run(test)


def test_a_second_unskip_is_refused(run: Callable[..., None]):
    async def test(calcify: Calcify):
        etag, _ = await calcify.skipped()
        reopened = await calcify.unskipped(etag)

        response = await calcify.unskip(reopened.etag)

        assert response.status_code == 409, response.text
        assert await calcify.store.all_held() == {T.uid: reopened}
        assert calcify.store.writes == ['create', 'update', 'update', 'delete']

    run(test)


def test_unskipping_needs_a_session():
    assert TestClient(app).post(UNSKIP, headers={'If-Match': '"1"'}).status_code == 401


def test_a_reopening_another_client_beat_is_refused(run: Callable[..., None]):
    async def test(calcify: Calcify):
        etag, made = await calcify.skipped()
        cancelled = (await calcify.store.all_held())[T.uid]
        calcify.store.meanwhile = [lambda: calcify.store.put(replace(cancelled, summary='Theirs'))]

        response = await calcify.unskip(etag)

        assert response.status_code == 412, response.text
        assert await calcify.store.held(ERRANDS.id) == (made,)
        assert 'delete' not in calcify.store.writes

    run(test)


@pytest.mark.parametrize(
    ('failure', 'warnings'), [(StoreError('down'), 1), (Conflict('no'), 0)], ids=['store error', 'refused']
)
def test_a_delete_that_fails_leaves_the_instance_and_the_task_open(
    run: Callable[..., None], caplog: pytest.LogCaptureFixture, failure: Exception, warnings: int
):
    async def test(calcify: Calcify):
        etag, made = await calcify.skipped()
        calcify.store.delete_failure = failure

        _ = await calcify.unskipped(etag)

        assert await calcify.store.held(ERRANDS.id) == (made,)
        assert calcify.store.writes.count('delete') == 1
        lines = [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING]
        assert len(lines) == warnings
        assert all(made.uid in line and made.summary not in line for line in lines)

    run(test)


def test_an_instance_deleted_elsewhere_is_not_warned_of(run: Callable[..., None], caplog: pytest.LogCaptureFixture):
    async def test(calcify: Calcify):
        etag, made = await calcify.skipped()
        calcify.store.remove(made.list_id, made.uid)

        _ = await calcify.unskipped(etag)

        assert [record for record in caplog.records if record.levelno >= logging.WARNING] == []

    run(test)


@pytest.mark.parametrize('theirs', [False, True], ids=['only calcify', 'another client too'])
def test_a_delete_behind_an_update_of_calcifys_own(
    run: Callable[..., None], context: Context, monkeypatch: pytest.MonkeyPatch, theirs: bool
):
    update = UpdateAction('bins', InstanceChanges(summary='Renamed'))
    context.database.replace_template(replace(OTHER, on_completed=(update,)))

    async def test(calcify: Calcify):
        delete = calcify.state.delete
        asked = asyncio.Event()

        async def noted(list_id: ListId, uid: TaskUid, *, if_match: ETag):
            asked.set()
            # nothing is awaited before this, so it is in the queue for the list once the event is seen
            await delete(list_id, uid, if_match=if_match)

        monkeypatch.setattr(calcify.state, 'delete', noted)
        async with reacting(context, calcify.state):
            etag, made = await calcify.skipped()
            plants = calcify.store.put(PLANTS)
            await calcify.state.sync()
            reached, release = calcify.store.hold_next('update')
            # another client completes it, so the next update is the reactor's
            _ = calcify.store.put(replace(plants, status=TaskStatus.COMPLETED, completed=datetime.now(UTC)))
            await calcify.state.sync()
            _ = await reached.wait()

            unskipping = asyncio.create_task(calcify.unskip(etag))
            _ = await asked.wait()
            if theirs:
                updated = (await calcify.store.all_held())[made.uid]
                _ = calcify.store.put(replace(updated, summary='Theirs'))
            release.set()

            assert (await unskipping).status_code == 200

        left = (await calcify.store.all_held()).get(made.uid)
        assert (None if left is None else left.summary) == ('Theirs' if theirs else None)
        assert calcify.store.writes.count('delete') == 1

    run(test)


@pytest.mark.parametrize('target', [ERRANDS.id, CHORES.id], ids=['into another list', 'into its own list'])
def test_a_skip_waits_for_an_unskip(run: Callable[..., None], context: Context, lock: WatchedLock, target: ListId):
    context.database.replace_template(replace(BINS, on_completed=(replace(CREATES_ITSELF, list_id=target),)))

    async def test(calcify: Calcify):
        etag, made = await calcify.skipped()

        unskipped, skipped = await overlapping(calcify, lock, 'delete', calcify.unskip(etag), calcify.skip())

        assert (unskipped.status_code, skipped.status_code) == (200, 200)
        held = await calcify.store.all_held()
        assert held[T.uid].status == TaskStatus.CANCELLED
        assert [task.uid for task in held.values() if task.is_open] == [made.uid]
        assert skipped.json()['next'] == as_sent(held[made.uid])

    run(test)


def test_an_unskip_waits_for_a_skip(run: Callable[..., None], lock: WatchedLock):
    async def test(calcify: Calcify):
        skipped, unskipped = await overlapping(
            calcify, lock, 'update', calcify.skip(), calcify.unskip(calcify.held.etag)
        )

        assert (skipped.status_code, unskipped.status_code) == (200, 412)
        assert (await calcify.store.all_held())[skip_uid(T.uid)].is_open
        assert calcify.store.writes == ['create', 'update']

    run(test)


def test_a_skip_can_be_taken_back_again_and_again(run: Callable[..., None]):
    async def test(calcify: Calcify):
        for _ in range(2):
            etag, made = await calcify.skipped()
            assert made.is_open and made.uid == skip_uid(T.uid)

            reopened = await calcify.unskipped(etag)

            assert await calcify.store.all_held() == {T.uid: reopened}

    run(test)


async def _cancel_elsewhere(calcify: Calcify, made: Task):
    _ = calcify.store.put(replace(made, status=TaskStatus.CANCELLED))
    await calcify.state.sync()


@pytest.mark.parametrize('followed', [False, True], ids=['no other instance', 'a follow-up'])
@pytest.mark.parametrize('finish', [_complete, _cancel_elsewhere], ids=['completed', 'cancelled'])
def test_a_second_skip_finds_the_finished_instance(run: Callable[..., None], finish: Touch, followed: bool):
    async def test(calcify: Calcify):
        etag, made = await calcify.skipped()
        await finish(calcify, made)
        if followed:
            _ = calcify.store.put(replace(made, uid='n2', prev_uid=made.uid))
            await calcify.state.sync()
        _ = await calcify.unskipped(etag)
        before = await calcify.store.all_held()

        response = await calcify.skip()

        assert response.status_code == 200, response.text
        assert response.json()['next'] == as_sent(before[made.uid])
        after = await calcify.store.all_held()
        assert after == before | {T.uid: after[T.uid]}
        assert after[T.uid].status == TaskStatus.CANCELLED
        assert calcify.store.writes.count('create') == 1
        if not followed:
            assert not any(task.is_open for task in after.values())
            started = await calcify.client.post(f'/api/templates/{BINS.id}/instances', json={})
            assert started.status_code == 201, started.text
            assert sum(task.is_open for task in (await calcify.store.all_held()).values()) == 1

    run(test)
