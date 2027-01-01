"""The history route, over a local copy of an in-memory store."""

import asyncio
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime

import httpx2
import pytest
from fastapi.testclient import TestClient

from calcify.api import Context
from calcify.api.wire import wire_task
from calcify.app import app
from calcify.model.tasks import ListId, Task, TaskList, TaskStatus, TaskUid
from tests.state.helpers import CHORES, ERRANDS, WatchedStore, pending, task
from tests.support.api import every_field_task, serving_tasks, session_cookie
from tests.support.task_store import InMemoryTaskStore

GARDEN = TaskList('garden', 'Garden')
OPEN, COMPLETED, CANCELLED = TaskStatus.NEEDS_ACTION, TaskStatus.COMPLETED, TaskStatus.CANCELLED


def url(uid: TaskUid, list_id: ListId = CHORES.id) -> str:
    return f'/api/lists/{list_id}/tasks/{uid}/history'


def instance(
    uid: TaskUid, prev_uid: TaskUid | None = None, list_id: ListId = CHORES.id, status: TaskStatus = COMPLETED
) -> Task:
    return replace(task(uid, list_id, status), prev_uid=prev_uid)


@pytest.fixture
def store() -> InMemoryTaskStore:
    """The copy holds its lists in this order."""
    return InMemoryTaskStore([CHORES, ERRANDS, GARDEN])


def hold(store: InMemoryTaskStore, *tasks: Task) -> list[Task]:
    """Puts the tasks on the server, and returns them as stored."""
    return [store.put(each) for each in tasks]


@pytest.fixture
def get(attached: Context, store: InMemoryTaskStore) -> Callable[[str], httpx2.Response]:
    """A signed-in ``GET`` from calcify, started on what the store holds."""

    def get(path: str) -> httpx2.Response:
        async def main() -> httpx2.Response:
            async with serving_tasks(attached, store) as (client, _):
                return await client.get(path)

        return asyncio.run(main())

    return get


type History = Callable[..., list[tuple[ListId, TaskUid]]]


@pytest.fixture
def history(get: Callable[[str], httpx2.Response]) -> History:
    """The list and UID of each task in a task's history."""

    def history(uid: TaskUid, list_id: ListId = CHORES.id) -> list[tuple[ListId, TaskUid]]:
        response = get(url(uid, list_id))
        assert response.status_code == 200
        return [(each['list_id'], each['uid']) for each in response.json()]

    return history


def test_the_chain_is_returned_newest_first_with_each_whole_task(
    store: InMemoryTaskStore, get: Callable[[str], httpx2.Response]
):
    full = replace(
        every_field_task(CHORES.id, 't1', ''),
        status=COMPLETED,
        completed=datetime(2027, 1, 3, tzinfo=UTC),
        template_id='bins',
        prev_uid='gone',
    )
    held = hold(
        store,
        instance('t4', 't3', ERRANDS.id, OPEN),
        instance('t3', 't2'),
        instance('t2', 't1', ERRANDS.id, CANCELLED),
        full,
    )

    response = get(url('t4', ERRANDS.id))

    assert response.status_code == 200
    assert response.json() == [wire_task(each).model_dump(mode='json') for each in held[1:]]


@pytest.mark.parametrize('reverse', [False, True], ids=['newest held first', 'oldest held first'])
def test_the_order_is_that_of_the_chain(store: InMemoryTaskStore, history: History, reverse: bool):
    # The older the instance, the later its completion time and due date.
    chain = [
        replace(instance(uid, prev), completed=datetime(2027, 1, day, tzinfo=UTC), due=date(2027, 1, day))
        for uid, prev, day in [('t4', 't3', 1), ('t3', 't2', 2), ('t2', 't1', 3), ('t1', None, 4)]
    ]
    _ = hold(store, *(reversed(chain) if reverse else chain))

    assert history('t4') == [('chores', 't3'), ('chores', 't2'), ('chores', 't1')]


@pytest.mark.parametrize('status', [OPEN, COMPLETED, CANCELLED])
def test_only_what_is_before_the_named_task_is_listed(store: InMemoryTaskStore, history: History, status: TaskStatus):
    _ = hold(store, instance('t4', 't3'), instance('t3', 't2'), instance('t2', 't1', status=status), instance('t1'))

    assert history('t2') == [('chores', 't1')]


@pytest.mark.parametrize('prev_uid', [None, 'gone'], ids=['no predecessor', 'predecessor not held'])
def test_a_task_with_nothing_before_it_has_no_history(
    store: InMemoryTaskStore, history: History, prev_uid: TaskUid | None
):
    _ = hold(store, instance('t1', prev_uid))

    assert history('t1') == []


def test_the_history_ends_at_a_gap(store: InMemoryTaskStore, history: History):
    _ = hold(store, instance('t3', 't2'), instance('t2', 'gone'), instance('t0'))

    assert history('t3') == [('chores', 't2')]


def test_the_walk_goes_on_past_other_templates(store: InMemoryTaskStore, history: History):
    _ = hold(
        store,
        replace(instance('t4', 't3'), template_id='bins'),
        replace(instance('t3', 't2'), template_id='plants'),
        instance('t2', 't1'),
        replace(instance('t1'), template_id='bins'),
    )

    assert history('t4') == [('chores', 't3'), ('chores', 't2'), ('chores', 't1')]


def test_an_open_predecessor_is_left_out_and_walked_past(store: InMemoryTaskStore, history: History):
    _ = hold(store, instance('t3', 't2'), instance('t2', 't1', status=OPEN), instance('t1'))

    assert history('t3') == [('chores', 't1')]


def test_a_predecessor_is_taken_from_the_list_of_the_task_that_names_it(store: InMemoryTaskStore, history: History):
    _ = hold(store, instance('t', 'p', ERRANDS.id), instance('p'), instance('p', list_id=ERRANDS.id))

    assert history('t', ERRANDS.id) == [('errands', 'p')]


def test_else_it_is_the_first_in_the_copy_and_the_walk_goes_on_from_there(store: InMemoryTaskStore, history: History):
    _ = hold(
        store,
        instance('t', 'p'),
        instance('p', 'r', GARDEN.id),
        instance('p', 'q', ERRANDS.id),
        instance('q'),
        instance('q', list_id=ERRANDS.id),
        instance('r'),
    )

    assert history('t') == [('errands', 'p'), ('errands', 'q')]


def test_a_task_with_the_named_uid_in_another_list_is_a_different_task(store: InMemoryTaskStore, history: History):
    _ = hold(store, instance('t', 'p'), instance('p', 't', ERRANDS.id), instance('t', list_id=ERRANDS.id))

    assert history('t') == [('errands', 'p'), ('errands', 't')]


@pytest.mark.parametrize(
    ('chain', 'listed'),
    [
        ([('t', 't')], []),
        ([('t', 'a'), ('a', 't')], ['a']),
        ([('t', 'a'), ('a', 'b'), ('b', 'a')], ['a', 'b']),
    ],
    ids=['itself', 'two naming each other', 'a loop further back'],
)
def test_a_loop_ends_and_lists_no_task_twice(
    store: InMemoryTaskStore, history: History, chain: list[tuple[TaskUid, TaskUid]], listed: list[TaskUid]
):
    _ = hold(store, *(instance(uid, prev) for uid, prev in chain))

    assert history('t') == [('chores', uid) for uid in listed]


@pytest.mark.parametrize(
    'path', [url('t', 'nowhere'), url('unknown'), url('t', ERRANDS.id)], ids=['list', 'uid', 'uid in another list']
)
def test_a_task_the_list_does_not_hold_is_not_found(
    store: InMemoryTaskStore, get: Callable[[str], httpx2.Response], path: str
):
    _ = hold(store, instance('t'))

    assert get(path).status_code == 404


def test_a_long_chain_is_returned_whole(store: InMemoryTaskStore, history: History):
    _ = hold(store, instance('0'), *(instance(str(n), str(n - 1)) for n in range(1, 2000)))

    assert history('1999') == [('chores', str(n)) for n in reversed(range(1999))]


def test_the_history_follows_the_copy(attached: Context, store: InMemoryTaskStore):
    _ = hold(store, instance('t4', 't3', status=OPEN), instance('t3'))

    async def main():
        async with serving_tasks(attached, store) as (client, state):
            completed = await client.post(f'/api/lists/{CHORES.id}/tasks/t4/complete')
            assert completed.status_code == 200
            _ = await state.create(instance('t5', 't4', status=OPEN))

            after_completing = await client.get(url('t5'))

            assert [each['uid'] for each in after_completing.json()] == ['t4', 't3']

            store.remove(CHORES.id, 't3')
            await state.sync()

            assert (await client.get(url('t4'))).json() == []

    asyncio.run(main())


def test_reading_a_history_uses_only_the_copy(attached: Context):
    async def main():
        store = WatchedStore()
        _ = hold(store, instance('t2', 't1'), instance('t1'))
        async with serving_tasks(attached, store) as (client, state):
            async with state.subscribe() as subscription:
                store.reachable = False
                loads, lookups = list(store.loads), store.lookups

                response = await client.get(url('t2'))

                assert response.status_code == 200
                assert [each['uid'] for each in response.json()] == ['t1']
                assert (store.writes, store.calls, store.loads, store.lookups) == ([], [], loads, lookups)
                assert await pending(subscription) == []

    asyncio.run(main())


def test_a_history_needs_a_session():
    assert TestClient(app).get(url('unknown')).status_code == 401


def test_a_history_with_a_dead_session_is_refused(attached: Context, dead_token: str):
    response = TestClient(app).get(url('unknown'), headers=session_cookie(dead_token))

    assert response.status_code == 401
