"""The task routes, over a local copy of an in-memory store."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from uuid import UUID

import httpx2
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from calcify.api import Context
from calcify.api.refusals import answering_refusals
from calcify.api.wire import TaskUpsertedEvent, change_event
from calcify.app import app
from calcify.db import Identity
from calcify.model.assignment import UnknownMember
from calcify.model.changes import TaskAdded, TaskUpdated
from calcify.model.duration import CalendarDuration
from calcify.model.ports import Conflict, NotFound, StoreError, UnwritableTask, WrongStatus
from calcify.model.tasks import Alarm, Task, TaskStatus
from calcify.state import State
from tests.state.helpers import CHORES, ERRANDS, WatchedStore, pending, task
from tests.support.api import EVERY_FIELD, every_field_task, serving_tasks, session_cookie, sign_in
from tests.support.task_store import InMemoryTaskStore

TASKS = f'/lists/{CHORES.id}/tasks'
NOWHERE = '/lists/nowhere/tasks'
FULL = every_field_task(CHORES.id, 'a', '')
"""A task with every field of ``TaskPatch`` set."""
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


async def holding(calcify: Calcify, held: Task | None = None) -> Task:
    """``held``, by default a plain open task, as stored through the local copy."""
    return await calcify.state.create(task('a') if held is None else held)


async def patch(calcify: Calcify, held: Task, body: object, etag: str | None = None) -> httpx2.Response:
    """``PATCH`` of ``held``, at its own ETag unless given another."""
    return await calcify.client.patch(
        f'{TASKS}/{held.uid}', json=body, headers={'If-Match': held.etag if etag is None else etag}
    )


@pytest.fixture
def sam(attached: Context) -> str:
    """The token of a second member, ``sam``."""
    return sign_in(attached, Identity('sub-2', 'Sam'))


def test_a_new_summary_leaves_the_other_fields(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify, FULL)
        # Subscribed after the task is stored, so only the edit is seen.
        async with calcify.state.subscribe() as subscription:
            response = await patch(calcify, held, {'summary': 'Feed the cat'})

            assert response.status_code == 200
            (stored,) = await calcify.held()
            assert response.json() == {'list_id': CHORES.id, 'uid': held.uid, 'etag': stored.etag}
            assert stored.etag != held.etag
            assert stored == replace(held, summary='Feed the cat', etag=stored.etag)
            assert await pending(subscription) == [TaskUpdated(held, stored)]

    run(test)


OFFSET = timezone(timedelta(hours=5, minutes=30))
REPLACEMENTS = [
    pytest.param({'description': 'All of them'}, replace(FULL, description='All of them'), id='new description'),
    pytest.param(
        {'due': '2027-01-03T09:30:00+05:30'},
        replace(FULL, due=datetime(2027, 1, 3, 9, 30, tzinfo=OFFSET)),
        id='new due',
    ),
    pytest.param(
        {'start': '2026-12-31T08:00:00+05:30'},
        replace(FULL, start=datetime(2026, 12, 31, 8, tzinfo=OFFSET)),
        id='new start',
    ),
    pytest.param({'priority': 5}, replace(FULL, priority=5), id='new priority'),
    pytest.param({'categories': ['shed']}, replace(FULL, categories=('shed',)), id='new categories'),
    pytest.param(
        {'alarm': {'before_due': 'PT1H'}},
        replace(FULL, alarm=Alarm(CalendarDuration.parse('PT1H'))),
        id='new alarm',
    ),
    pytest.param({'assignee': 'sam'}, replace(FULL, assignee='sam'), id='new assignee'),
]
CLEARINGS = [
    pytest.param({'description': None}, replace(FULL, description=None), id='no description'),
    # An alarm needs a due date, so the two are cleared together.
    pytest.param({'due': None, 'alarm': None}, replace(FULL, due=None, alarm=None), id='no due'),
    pytest.param({'start': None}, replace(FULL, start=None), id='no start'),
    pytest.param({'alarm': None}, replace(FULL, alarm=None), id='no alarm'),
    pytest.param({'assignee': None}, replace(FULL, assignee=None), id='no assignee'),
    pytest.param({'priority': None}, replace(FULL, priority=0), id='no priority'),
    pytest.param({'categories': None}, replace(FULL, categories=()), id='no categories'),
]


@pytest.mark.parametrize(('body', 'expected'), [*REPLACEMENTS, *CLEARINGS])
def test_a_named_field_is_the_only_one_changed(
    run: Callable[[Test], None], sam: str, body: dict[str, object], expected: Task
):
    async def test(calcify: Calcify):
        held = await holding(calcify, FULL)

        response = await patch(calcify, held, body)

        assert response.status_code == 200
        (stored,) = await calcify.held()
        assert stored == replace(expected, etag=response.json()['etag'])

    run(test)


@pytest.mark.parametrize(
    ('body', 'headers'),
    [
        ({'summary': None}, {'If-Match': '"1"'}),
        ({'colour': 'red'}, {'If-Match': '"1"'}),
        ({'summary': 'x'}, {}),
    ],
    ids=['null summary', 'unknown field', 'no If-Match'],
)
def test_an_invalid_edit_is_refused_before_the_task_is_looked_up(
    run: Callable[[Test], None], body: dict[str, object], headers: dict[str, str]
):
    async def test(calcify: Calcify):
        response = await calcify.client.patch(f'{TASKS}/nothing', json=body, headers=headers)

        assert response.status_code == 422

    run(test)


@pytest.mark.parametrize('path', [f'{NOWHERE}/a', f'{TASKS}/nothing'], ids=['unknown list', 'unknown uid'])
def test_editing_an_unknown_task_is_not_found(run: Callable[[Test], None], path: str):
    async def test(calcify: Calcify):
        held = await holding(calcify)

        response = await calcify.client.patch(path, json={'summary': 'x'}, headers={'If-Match': held.etag})

        assert response.status_code == 404

    run(test)


MANGLED: dict[str, Callable[[str], str]] = {
    'stale': lambda _: '"stale"',
    'unquoted': lambda etag: etag.strip('"'),
    'weak': lambda etag: f'W/{etag}',
    'any': lambda _: '*',
}


@pytest.mark.parametrize('mangled', MANGLED.values(), ids=MANGLED.keys())
def test_only_the_exact_etag_matches(run: Callable[[Test], None], mangled: Callable[[str], str]):
    async def test(calcify: Calcify):
        held = await holding(calcify)

        response = await patch(calcify, held, {'summary': 'x'}, etag=mangled(held.etag))

        assert response.status_code == 412
        assert await calcify.held() == (held,)

    run(test)


@pytest.mark.parametrize(
    ('status', 'body'),
    [(TaskStatus.NEEDS_ACTION, {'assignee': 'nobody'}), (TaskStatus.COMPLETED, {'summary': 'x'})],
    ids=['unknown assignee', 'completed task'],
)
def test_a_stale_etag_is_answered_first(run: Callable[[Test], None], status: TaskStatus, body: dict[str, str]):
    async def test(calcify: Calcify):
        held = await holding(calcify, task('a', status=status))

        response = await patch(calcify, held, body, etag='"stale"')

        assert response.status_code == 412
        assert await calcify.held() == (held,)

    run(test)


@pytest.mark.parametrize('body', [{'summary': 'x'}, {'assignee': 'nobody'}], ids=['valid', 'unknown assignee'])
@pytest.mark.parametrize('status', [TaskStatus.COMPLETED, TaskStatus.CANCELLED])
def test_a_finished_task_cannot_be_edited(run: Callable[[Test], None], status: TaskStatus, body: dict[str, str]):
    async def test(calcify: Calcify):
        held = await holding(calcify, task('a', status=status))

        response = await patch(calcify, held, body)

        assert response.status_code == 409
        assert await calcify.held() == (held,)

    run(test)


def test_an_edit_to_an_assignee_that_names_no_member_is_refused(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify)

        response = await patch(calcify, held, {'assignee': 'nobody'})

        assert response.status_code == 422
        assert await calcify.held() == (held,)

    run(test)


def test_an_edit_cannot_assign_a_removed_member(run: Callable[[Test], None], removed_member: str):
    async def test(calcify: Calcify):
        held = await holding(calcify)

        response = await patch(calcify, held, {'assignee': removed_member})

        assert response.status_code == 422
        assert await calcify.held() == (held,)

    run(test)


def test_the_second_claim_at_one_etag_is_refused(run: Callable[[Test], None], sam: str):
    async def test(calcify: Calcify):
        held = await holding(calcify)

        first = await patch(calcify, held, {'assignee': 'dan'})
        second = await calcify.client.patch(
            f'{TASKS}/{held.uid}', json={'assignee': 'sam'}, headers={'If-Match': held.etag, **session_cookie(sam)}
        )

        assert (first.status_code, second.status_code) == (200, 412)
        (stored,) = await calcify.held()
        assert stored.assignee == 'dan'

    run(test)


@pytest.mark.parametrize(
    ('before', 'after'),
    [(None, 'sam'), ('sam', 'dan'), ('sam', None)],
    ids=['assign another', 'take', 'unassign another'],
)
def test_a_member_may_assign_any_task(run: Callable[[Test], None], sam: str, before: str | None, after: str | None):
    async def test(calcify: Calcify):
        held = await holding(calcify, replace(task('a'), assignee=before))

        response = await patch(calcify, held, {'assignee': after})

        assert response.status_code == 200
        (stored,) = await calcify.held()
        assert stored.assignee == after

    run(test)


def test_an_edit_keeps_an_assignee_that_names_no_member(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify, replace(task('a'), assignee='ghost'))
        async with calcify.state.subscribe() as subscription:
            response = await patch(calcify, held, {'summary': 'x'})

            assert response.status_code == 200
            (stored,) = await calcify.held()
            assert stored.assignee == 'ghost'
            (change,) = await pending(subscription)
            assert change == TaskUpdated(held, stored)
            event = change_event(change)
            assert isinstance(event, TaskUpsertedEvent)
            assert event.data.assignee == 'ghost'

    run(test)


def test_an_assignee_that_names_no_member_cannot_be_set_again(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify, replace(task('a'), assignee='ghost'))

        response = await patch(calcify, held, {'assignee': 'ghost'})

        assert response.status_code == 422
        assert await calcify.held() == (held,)

    run(test)


@pytest.mark.parametrize('body', [{}, {'summary': 'Task a'}], ids=['empty', 'the value it has'])
def test_an_edit_that_changes_nothing_writes_nothing(run: Callable[[Test], None], body: dict[str, str]):
    async def test(calcify: Calcify):
        held = await holding(calcify)
        async with calcify.state.subscribe() as subscription:
            response = await patch(calcify, held, body)

            assert response.status_code == 200
            assert response.json()['etag'] == held.etag
            assert await pending(subscription) == []
            assert await calcify.held() == (held,)

    run(test)


def test_an_edit_that_another_client_beat_is_refused(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify)
        async with calcify.state.subscribe() as subscription:
            theirs = calcify.store.put(replace(held, summary='Theirs'))

            response = await patch(calcify, held, {'summary': 'Mine'})

            assert response.status_code == 412
            assert await pending(subscription) == [TaskUpdated(held, theirs)]
            assert await calcify.held() == (theirs,)

    run(test)


@pytest.mark.parametrize(
    ('refusal', 'code'),
    [(UnwritableTask('no'), 422), (StoreError('down'), 502)],
    ids=['unwritable', 'store error'],
)
def test_an_edit_the_store_refuses_is_not_published(attached: Context, refusal: Exception, code: int):
    async def main():
        store = WatchedStore()
        async with serving_tasks(attached, store) as (client, state):
            held = await state.create(task('a'))
            store.write_failure = refusal
            async with state.subscribe() as subscription:
                response = await client.patch(
                    f'{TASKS}/{held.uid}', json={'summary': 'x'}, headers={'If-Match': held.etag}
                )

                assert response.status_code == code
                assert await pending(subscription) == []
                assert store.writes == ['create', 'update']

    asyncio.run(main())


def test_editing_needs_a_session():
    response = TestClient(app).patch(f'{TASKS}/a', json={'summary': 'x'}, headers={'If-Match': '"1"'})

    assert response.status_code == 401


def test_editing_with_a_dead_session_is_refused(attached: Context, dead_token: str):
    headers = {'If-Match': '"1"', **session_cookie(dead_token)}

    response = TestClient(app).patch(f'{TASKS}/a', json={'summary': 'x'}, headers=headers)

    assert response.status_code == 401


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
