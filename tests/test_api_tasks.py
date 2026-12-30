"""The task routes, over a local copy of an in-memory store."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

import httpx2
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from calcify.api import Context
from calcify.api.refusals import answering_refusals
from calcify.app import app
from calcify.db import Identity
from calcify.model.assignment import UnknownMember
from calcify.model.changes import TaskAdded
from calcify.model.ports import Conflict, NotFound, StoreError, UnwritableTask, WrongStatus
from calcify.model.tasks import Task
from calcify.state import State
from tests.state.helpers import CHORES, ERRANDS, WatchedStore, pending, task
from tests.support.api import EVERY_FIELD, every_field_task, serving_tasks, session_cookie
from tests.support.task_store import InMemoryTaskStore

TASKS = f'/lists/{CHORES.id}/tasks'
NOWHERE = '/lists/nowhere/tasks'
INVALID = [
    pytest.param({}, id='no summary'),
    pytest.param({'summary': 'x', 'colour': 'red'}, id='unknown field'),
    pytest.param({'summary': 'x', 'priority': 10}, id='priority of 10'),
    pytest.param({'summary': 'x', 'due': '2027-01-02T09:30:00'}, id='due without a timezone'),
]


def test_the_attached_writer_is_a_local_copy_that_holds_no_lists(attached: Context):
    with pytest.raises(NotFound):
        _ = asyncio.run(attached.writer.create(task('a')))


@dataclass
class Calcify:
    """The app, and the other ends of its local copy."""

    client: httpx2.AsyncClient
    state: State
    store: InMemoryTaskStore

    async def held(self) -> tuple[Task, ...]:
        """What the store holds in the list."""
        return (await self.store.load(CHORES.id)).tasks


type Test = Callable[[Calcify], Awaitable[None]]


@pytest.fixture
def store() -> InMemoryTaskStore:
    return InMemoryTaskStore([CHORES, ERRANDS])


@pytest.fixture
def run(attached: Context, store: InMemoryTaskStore) -> Callable[[Test], None]:
    """Runs a test on one event loop. The signed-in member is ``dan``."""

    def run(test: Test):
        async def main():
            async with serving_tasks(attached, store) as (client, state):
                await test(Calcify(client, state, store))

        asyncio.run(main())

    return run


def test_a_task_is_stored_as_sent(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        response = await calcify.client.post(TASKS, json=EVERY_FIELD)

        assert response.status_code == 201
        (stored,) = await calcify.held()
        assert response.json() == {'list_id': CHORES.id, 'uid': stored.uid, 'etag': stored.etag}
        assert stored == every_field_task(CHORES.id, stored.uid, stored.etag)

    run(test)


def test_a_subscriber_has_the_new_task_when_the_response_arrives(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        async with calcify.state.subscribe() as subscription:
            _ = await calcify.client.post(TASKS, json={'summary': 'Bins'})

            (stored,) = await calcify.held()
            assert await pending(subscription) == [TaskAdded(stored)]

    run(test)


def test_each_task_gets_its_own_random_uid(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        responses = [await calcify.client.post(TASKS, json={'summary': 'Bins'}) for _ in range(2)]

        first, second = (response.json()['uid'] for response in responses)
        assert UUID(first).version == UUID(second).version == 4
        assert {held.uid for held in await calcify.held()} == {first, second}
        assert first != second

    run(test)


def test_a_task_with_only_a_summary_gets_the_defaults(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        response = await calcify.client.post(TASKS, json={'summary': 'Bins'})

        assert response.status_code == 201
        (stored,) = await calcify.held()
        assert stored == Task(list_id=CHORES.id, uid=stored.uid, etag=stored.etag, summary='Bins')

    run(test)


@pytest.fixture
def removed_member(attached: Context) -> str:
    member = attached.database.sign_in(Identity('sub-2', 'Sam')).member
    _ = attached.database.remove_member(member.id)
    return member.id


def test_an_assignee_that_names_no_member_is_refused(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        response = await calcify.client.post(TASKS, json={'summary': 'Bins', 'assignee': 'nobody'})

        assert response.status_code == 422
        assert await calcify.held() == ()

    run(test)


def test_a_removed_member_cannot_be_assigned(run: Callable[[Test], None], removed_member: str):
    async def test(calcify: Calcify):
        response = await calcify.client.post(TASKS, json={'summary': 'Bins', 'assignee': removed_member})

        assert response.status_code == 422
        assert await calcify.held() == ()

    run(test)


@pytest.mark.parametrize('assignee', [None, 'dan', 'nobody'])
def test_an_unknown_list_is_not_found(run: Callable[[Test], None], assignee: str | None):
    async def test(calcify: Calcify):
        response = await calcify.client.post(NOWHERE, json={'summary': 'Bins', 'assignee': assignee})

        assert response.status_code == 404
        assert await calcify.held() == ()

    run(test)


@pytest.mark.parametrize('body', INVALID)
def test_an_invalid_body_is_refused_before_the_list_is_looked_up(run: Callable[[Test], None], body: dict[str, object]):
    async def test(calcify: Calcify):
        response = await calcify.client.post(NOWHERE, json=body)

        assert response.status_code == 422

    run(test)


@pytest.mark.parametrize('body', [{'summary': 'Bins'}, {}], ids=['valid', 'invalid'])
def test_creating_needs_a_session(body: dict[str, str]):
    response = TestClient(app).post(TASKS, json=body)

    assert response.status_code == 401


def test_creating_with_a_dead_session_is_refused(attached: Context, dead_token: str):
    response = TestClient(app).post(TASKS, json={'summary': 'Bins'}, headers=session_cookie(dead_token))

    assert response.status_code == 401


@pytest.mark.parametrize(
    ('refusal', 'code'),
    [(UnwritableTask('no'), 422), (StoreError('down'), 502), (Conflict('taken'), 409)],
    ids=['unwritable', 'store error', 'conflict'],
)
def test_a_task_the_store_refuses_is_not_published(attached: Context, refusal: Exception, code: int):
    async def main():
        store = WatchedStore()
        store.write_failure = refusal
        async with serving_tasks(attached, store) as (client, state):
            async with state.subscribe() as subscription:
                response = await client.post(TASKS, json={'summary': 'Bins'})

                assert response.status_code == code
                assert await pending(subscription) == []
                assert store.writes == ['create']

    asyncio.run(main())


@pytest.mark.parametrize(
    ('refusal', 'takes_if_match', 'code'),
    [
        (NotFound('gone'), True, 404),
        (Conflict('stale'), True, 412),
        (Conflict('taken'), False, 409),
        (WrongStatus('done'), True, 409),
        (UnknownMember('who'), True, 422),
        (UnwritableTask('no'), True, 422),
        (StoreError('down'), True, 502),
    ],
)
def test_each_refusal_has_its_status(refusal: Exception, takes_if_match: bool, code: int):
    with pytest.raises(HTTPException) as answer, answering_refusals(takes_if_match=takes_if_match):
        raise refusal

    assert (answer.value.status_code, answer.value.detail) == (code, str(refusal))


def test_another_value_error_is_left_alone():
    with pytest.raises(ValueError, match='a bug'), answering_refusals(takes_if_match=True):
        raise ValueError('a bug')
