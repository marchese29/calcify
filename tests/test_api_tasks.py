"""The task routes, over a local copy of an in-memory store."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any
from uuid import UUID

import httpx2
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from calcify.api import Context
from calcify.api.refusals import answering_refusals
from calcify.api.template_bodies import UnknownId
from calcify.api.wire import TaskUpsertedEvent, change_event
from calcify.app import app
from calcify.db import Identity, NoSuchTemplate
from calcify.model.assignment import UnknownMember
from calcify.model.changes import TaskAdded, TaskDeleted, TaskUpdated, TemplateAdded
from calcify.model.duration import CalendarDuration
from calcify.model.ports import Conflict, NotFound, StoreError, Subscription, UnwritableTask, WrongStatus
from calcify.model.tasks import Alarm, Task, TaskState, TaskStatus
from calcify.model.templates import CalendarSchedule, InvalidSchedule
from calcify.state import State
from tests.state.helpers import CHORES, ERRANDS, WatchedStore, pending, task
from tests.support.account import TIMEZONE
from tests.support.api import EVERY_FIELD, a_template, every_field_task, serving_tasks, session_cookie, sign_in
from tests.support.clock import Clock
from tests.support.task_store import InMemoryTaskStore

TASKS = f'/api/lists/{CHORES.id}/tasks'
NOWHERE = '/api/lists/nowhere/tasks'
FULL = every_field_task(CHORES.id, 'a', '')
"""A task with every field of ``TaskPatch`` set but the state and its reason, so it is to do."""
INVALID = [
    pytest.param({}, id='no summary'),
    pytest.param({'summary': ''}, id='empty summary'),
    pytest.param({'summary': '  '}, id='summary of whitespace'),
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
def run(attached: Context, store: InMemoryTaskStore, clock: Clock) -> Callable[[Test], None]:
    """Runs a test on one event loop. The signed-in member is ``dan``, and the app tells the time by ``clock``."""

    def run(test: Test):
        async def main():
            async with serving_tasks(replace(attached, clock=clock), store) as (client, state):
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
        ({'summary': ''}, {'If-Match': '"1"'}),
        ({'summary': '  '}, {'If-Match': '"1"'}),
        ({'colour': 'red'}, {'If-Match': '"1"'}),
        ({'summary': 'x'}, {}),
        ({'state': 'waiting'}, {'If-Match': '"1"'}),
        ({'state': ''}, {'If-Match': '"1"'}),
        ({'state': 'blocked', 'blocked_reason': ''}, {'If-Match': '"1"'}),
        ({'state': 'blocked', 'blocked_reason': 'a\nb'}, {'If-Match': '"1"'}),
    ],
    ids=[
        'null summary',
        'empty summary',
        'summary of whitespace',
        'unknown field',
        'no If-Match',
        'unknown state',
        'empty state',
        'empty reason',
        'reason of two lines',
    ],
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


@pytest.mark.parametrize(
    ('body', 'summary'),
    [({'priority': 1}, ''), ({'summary': 'Bins'}, 'Bins')],
    ids=['another field', 'a title'],
)
def test_a_task_another_client_left_untitled_can_be_edited(
    run: Callable[[Test], None], body: dict[str, object], summary: str
):
    async def test(calcify: Calcify):
        held = await holding(calcify, replace(task('a'), summary=''))

        response = await patch(calcify, held, body)

        assert response.status_code == 200
        (stored,) = await calcify.held()
        assert stored.summary == summary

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


TO_DO = FULL
IN_PROGRESS = replace(FULL, state=TaskState.IN_PROGRESS)
BLOCKED = replace(FULL, state=TaskState.BLOCKED, blocked_reason='Waiting for a part')
BLOCKED_WITHOUT_REASON = replace(FULL, state=TaskState.BLOCKED)
IN_EACH_STATE = [
    pytest.param(TO_DO, id='to do'),
    pytest.param(IN_PROGRESS, id='in progress'),
    pytest.param(BLOCKED, id='blocked'),
]


async def patched(calcify: Calcify, held: Task, body: object, expected: Task):
    """Patches ``held``, which is then ``expected`` at the answered ETag. Only a change is written."""
    response = await patch(calcify, held, body)

    assert response.status_code == 200
    (stored,) = await calcify.held()
    assert response.json() == {'list_id': CHORES.id, 'uid': held.uid, 'etag': stored.etag}
    assert stored == replace(expected, etag=stored.etag)
    assert (stored.etag == held.etag) == (expected == held)


@pytest.mark.parametrize(
    ('body', 'changes'),
    [
        ({'state': 'in-progress'}, {'state': TaskState.IN_PROGRESS, 'blocked_reason': None}),
        ({'state': 'blocked', 'blocked_reason': 'No bags'}, {'state': TaskState.BLOCKED, 'blocked_reason': 'No bags'}),
        ({'state': 'blocked'}, {'state': TaskState.BLOCKED}),
        ({'state': None}, {'state': None, 'blocked_reason': None}),
        ({'state': None, 'blocked_reason': None}, {'state': None, 'blocked_reason': None}),
    ],
    ids=['start', 'block with a reason', 'block', 'unblock', 'unblock naming the reason'],
)
@pytest.mark.parametrize('before', IN_EACH_STATE)
def test_a_state_is_set_from_any_state(
    run: Callable[[Test], None], before: Task, body: dict[str, object], changes: dict[str, Any]
):
    async def test(calcify: Calcify):
        held = await holding(calcify, before)

        await patched(calcify, held, body, replace(held, **changes))

    run(test)


@pytest.mark.parametrize('reason', ['No bags', None], ids=['new reason', 'no reason'])
@pytest.mark.parametrize('before', [BLOCKED, BLOCKED_WITHOUT_REASON], ids=['with a reason', 'without one'])
def test_the_reason_of_a_blocked_task_can_be_changed_alone(
    run: Callable[[Test], None], before: Task, reason: str | None
):
    async def test(calcify: Calcify):
        held = await holding(calcify, before)

        await patched(calcify, held, {'blocked_reason': reason}, replace(held, blocked_reason=reason))

    run(test)


@pytest.mark.parametrize('before', IN_EACH_STATE)
def test_another_field_leaves_the_state_and_reason(run: Callable[[Test], None], before: Task):
    async def test(calcify: Calcify):
        held = await holding(calcify, before)

        await patched(calcify, held, {'summary': 'Feed the cat'}, replace(held, summary='Feed the cat'))

    run(test)


@pytest.mark.parametrize('before', [TO_DO, IN_PROGRESS], ids=['to do', 'in progress'])
def test_no_reason_is_accepted_on_a_task_that_is_not_blocked(run: Callable[[Test], None], before: Task):
    async def test(calcify: Calcify):
        held = await holding(calcify, before)

        await patched(calcify, held, {'blocked_reason': None}, held)

    run(test)


@pytest.mark.parametrize(
    ('before', 'body'),
    [
        pytest.param(TO_DO, {}, id='to do'),
        pytest.param(IN_PROGRESS, {}, id='in progress'),
        *(
            pytest.param(before.values[0], {'state': state}, id=f'{before.id}, then {state}')
            for before in IN_EACH_STATE
            for state in (None, 'in-progress')
        ),
    ],
)
def test_a_reason_is_refused_on_a_task_not_left_blocked(
    run: Callable[[Test], None], before: Task, body: dict[str, object]
):
    async def test(calcify: Calcify):
        held = await holding(calcify, before)

        response = await patch(calcify, held, {**body, 'blocked_reason': 'No bags'})

        assert response.status_code == 422
        assert await calcify.held() == (held,)

    run(test)


@pytest.mark.parametrize(
    ('status', 'path', 'etag', 'code'),
    [
        (TaskStatus.NEEDS_ACTION, f'{TASKS}/nothing', None, 404),
        (TaskStatus.COMPLETED, f'{TASKS}/a', '"stale"', 412),
        (TaskStatus.COMPLETED, f'{TASKS}/a', None, 409),
        (TaskStatus.CANCELLED, f'{TASKS}/a', None, 409),
    ],
    ids=['unknown task', 'stale ETag', 'completed task', 'cancelled task'],
)
def test_a_reason_on_a_task_not_blocked_is_the_last_refusal(
    run: Callable[[Test], None], status: TaskStatus, path: str, etag: str | None, code: int
):
    async def test(calcify: Calcify):
        held = await holding(calcify, task('a', status=status))

        response = await calcify.client.patch(
            path, json={'blocked_reason': 'No bags'}, headers={'If-Match': etag or held.etag}
        )

        assert response.status_code == code
        assert await calcify.held() == (held,)

    run(test)


def test_one_patch_changes_the_title_assignee_and_state(run: Callable[[Test], None], sam: str):
    async def test(calcify: Calcify):
        held = await holding(calcify, FULL)
        body = {'summary': 'Feed the cat', 'assignee': 'sam', 'state': 'blocked', 'blocked_reason': ' No food '}
        expected = replace(
            held, summary='Feed the cat', assignee='sam', state=TaskState.BLOCKED, blocked_reason=' No food '
        )

        await patched(calcify, held, body, expected)

    run(test)


@pytest.mark.parametrize(
    'body',
    [{'assignee': 'nobody', 'state': 'blocked'}, {'state': 'in-progress', 'blocked_reason': 'No food'}],
    ids=['unknown assignee', 'refused reason'],
)
def test_a_refused_patch_changes_none_of_its_fields(run: Callable[[Test], None], body: dict[str, object]):
    async def test(calcify: Calcify):
        held = await holding(calcify)

        response = await patch(calcify, held, {'summary': 'Feed the cat', **body})

        assert response.status_code == 422
        assert await calcify.held() == (held,)

    run(test)


def test_a_state_is_published_and_kept_through_completing_and_reopening(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify)
        _ = await calcify.state.create(replace(task('b'), prev_uid=held.uid))

        async def upserted(subscription: Subscription) -> tuple[TaskState | None, str | None]:
            (change,) = await pending(subscription)
            event = change_event(change)
            assert isinstance(event, TaskUpsertedEvent)
            return event.data.state, event.data.blocked_reason

        async with calcify.state.subscribe() as subscription:
            blocked = await patch(calcify, held, {'state': 'blocked', 'blocked_reason': 'No bags'})

            assert await upserted(subscription) == (TaskState.BLOCKED, 'No bags')

        completed = await calcify.client.post(f'{TASKS}/{held.uid}/complete')
        (entry,) = (await calcify.client.get(f'{TASKS}/b/history')).json()

        assert blocked.status_code == completed.status_code == 200
        assert (entry['uid'], entry['state'], entry['blocked_reason']) == (held.uid, None, None)

        async with calcify.state.subscribe() as subscription:
            reopened = await reopen(calcify, held, etag=completed.json()['etag'])

            assert reopened.status_code == 200
            assert await upserted(subscription) == (TaskState.BLOCKED, 'No bags')

    run(test)


STARTED = datetime(2027, 1, 15, 8, tzinfo=UTC)
"""Where ``Clock`` starts (1_800_000_000)."""
DONE = replace(task('a'), status=TaskStatus.COMPLETED, completed=datetime(2026, 12, 30, 12, tzinfo=UTC))


async def complete(calcify: Calcify, held: Task, headers: dict[str, str] | None = None) -> httpx2.Response:
    return await calcify.client.post(f'{TASKS}/{held.uid}/complete', headers=headers)


async def reopen(calcify: Calcify, held: Task, etag: str | None = None) -> httpx2.Response:
    """``POST .../reopen`` of ``held``, at its own ETag unless given another."""
    return await calcify.client.post(
        f'{TASKS}/{held.uid}/reopen', headers={'If-Match': held.etag if etag is None else etag}
    )


def test_completing_a_task_records_the_time(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify, FULL)
        async with calcify.state.subscribe() as subscription:
            response = await complete(calcify, held)

            assert response.status_code == 200
            (stored,) = await calcify.held()
            assert response.json() == {'list_id': CHORES.id, 'uid': held.uid, 'etag': stored.etag}
            assert stored.etag != held.etag
            assert stored == replace(held, status=TaskStatus.COMPLETED, completed=STARTED, etag=stored.etag)
            assert stored.completed is not None and stored.completed.utcoffset() == timedelta(0)
            assert await pending(subscription) == [TaskUpdated(held, stored)]

    run(test)


def test_the_completion_time_has_no_fraction_of_a_second(run: Callable[[Test], None], clock: Clock):
    clock.now += 0.75

    async def test(calcify: Calcify):
        held = await holding(calcify)

        _ = await complete(calcify, held)

        (stored,) = await calcify.held()
        assert stored.completed == STARTED
        assert stored.completed is not None and stored.completed.microsecond == 0

    run(test)


@pytest.mark.parametrize(
    'finished', [DONE, task('a', status=TaskStatus.CANCELLED)], ids=['completed task', 'cancelled task']
)
def test_a_finished_task_cannot_be_completed(run: Callable[[Test], None], finished: Task):
    async def test(calcify: Calcify):
        held = await holding(calcify, finished)

        response = await complete(calcify, held)

        assert response.status_code == 409
        assert await calcify.held() == (held,)

    run(test)


def test_completing_ignores_if_match(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify)

        response = await complete(calcify, held, {'If-Match': '"stale"'})

        assert response.status_code == 200

    run(test)


def test_a_completion_is_reapplied_to_another_clients_change(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify)
        theirs = calcify.store.put(replace(held, summary='Theirs'))

        response = await complete(calcify, held)

        assert response.status_code == 200
        (stored,) = await calcify.held()
        assert stored == replace(theirs, status=TaskStatus.COMPLETED, completed=STARTED, etag=response.json()['etag'])

    run(test)


def test_a_reapplied_completion_keeps_the_time_it_was_asked(attached: Context, clock: Clock):
    def advance():
        clock.now += 60

    async def main():
        store = WatchedStore()
        async with serving_tasks(replace(attached, clock=clock), store) as (client, state):
            held = await state.create(task('a'))
            _ = store.put(replace(held, summary='Theirs'))
            store.meanwhile = [advance]

            response = await client.post(f'{TASKS}/a/complete')

            assert response.status_code == 200
            assert store.writes == ['create', 'update', 'update']
            (stored,) = (await store.load(CHORES.id)).tasks
            assert stored.completed == STARTED

    asyncio.run(main())


def test_a_task_another_client_completed_cannot_be_completed(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify)
        theirs = calcify.store.put(replace(DONE, etag=held.etag))

        response = await complete(calcify, held)

        assert response.status_code == 409
        assert await calcify.held() == (theirs,)

    run(test)


def test_completing_a_task_another_client_deleted_is_not_found(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify)
        calcify.store.remove(CHORES.id, held.uid)

        response = await complete(calcify, held)

        assert response.status_code == 404

    run(test)


def test_a_completion_refused_three_times_is_a_conflict(attached: Context):
    async def main():
        store = WatchedStore()
        async with serving_tasks(attached, store) as (client, state):
            _ = await state.create(task('a'))
            store.write_failure = Conflict('changed again')

            response = await client.post(f'{TASKS}/a/complete')

            assert response.status_code == 409
            assert store.writes == ['create', 'update', 'update', 'update']

    asyncio.run(main())


@pytest.mark.parametrize('path', [f'{NOWHERE}/a', f'{TASKS}/nothing'], ids=['unknown list', 'unknown uid'])
def test_completing_an_unknown_task_is_not_found(run: Callable[[Test], None], path: str):
    async def test(calcify: Calcify):
        _ = await holding(calcify)

        response = await calcify.client.post(f'{path}/complete')

        assert response.status_code == 404

    run(test)


def test_reopening_clears_the_completion_time(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify, replace(DONE, assignee='dan'))
        async with calcify.state.subscribe() as subscription:
            response = await reopen(calcify, held)

            assert response.status_code == 200
            (stored,) = await calcify.held()
            assert response.json() == {'list_id': CHORES.id, 'uid': held.uid, 'etag': stored.etag}
            assert stored.etag != held.etag
            assert stored == replace(held, status=TaskStatus.NEEDS_ACTION, completed=None, etag=stored.etag)
            assert await pending(subscription) == [TaskUpdated(held, stored)]

    run(test)


@pytest.mark.parametrize(
    'unfinished', [task('a'), task('a', status=TaskStatus.CANCELLED)], ids=['open task', 'cancelled task']
)
def test_only_a_completed_task_can_be_reopened(run: Callable[[Test], None], unfinished: Task):
    async def test(calcify: Calcify):
        held = await holding(calcify, unfinished)

        response = await reopen(calcify, held)

        assert response.status_code == 409
        assert await calcify.held() == (held,)

    run(test)


def test_reopening_at_a_stale_etag_is_refused(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify, DONE)

        response = await reopen(calcify, held, etag='"stale"')

        assert response.status_code == 412
        assert await calcify.held() == (held,)

    run(test)


def test_reopening_again_at_the_completed_etag_is_refused(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify, DONE)
        _ = await reopen(calcify, held)
        reopened = await calcify.held()

        response = await reopen(calcify, held)

        assert response.status_code == 412
        assert await calcify.held() == reopened

    run(test)


def test_reopening_without_if_match_is_refused_before_the_task_is_looked_up(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        response = await calcify.client.post(f'{TASKS}/nothing/reopen')

        assert response.status_code == 422

    run(test)


@pytest.mark.parametrize('path', [f'{NOWHERE}/a', f'{TASKS}/nothing'], ids=['unknown list', 'unknown uid'])
def test_reopening_an_unknown_task_is_not_found(run: Callable[[Test], None], path: str):
    async def test(calcify: Calcify):
        held = await holding(calcify, DONE)

        response = await calcify.client.post(f'{path}/reopen', headers={'If-Match': held.etag})

        assert response.status_code == 404

    run(test)


def test_a_reopened_task_can_be_completed_again(run: Callable[[Test], None], clock: Clock):
    async def test(calcify: Calcify):
        held = await holding(calcify)
        first = await complete(calcify, held)

        clock.now += 60
        reopened = await reopen(calcify, held, etag=first.json()['etag'])
        clock.now += 60
        second = await complete(calcify, held)

        assert (first.status_code, reopened.status_code, second.status_code) == (200, 200, 200)
        (stored,) = await calcify.held()
        assert stored.completed == STARTED + timedelta(minutes=2)

    run(test)


@pytest.mark.parametrize(('action', 'before'), [('complete', task('a')), ('reopen', DONE)], ids=['complete', 'reopen'])
def test_a_status_change_the_store_fails_is_not_published(attached: Context, action: str, before: Task):
    async def main():
        store = WatchedStore()
        async with serving_tasks(attached, store) as (client, state):
            held = await state.create(before)
            store.write_failure = StoreError('down')
            async with state.subscribe() as subscription:
                response = await client.post(f'{TASKS}/{held.uid}/{action}', headers={'If-Match': held.etag})

                assert response.status_code == 502
                assert await pending(subscription) == []
                assert store.writes == ['create', 'update']

    asyncio.run(main())


@pytest.mark.parametrize('action', ['complete', 'reopen'])
def test_a_status_change_needs_a_session(action: str):
    response = TestClient(app).post(f'{TASKS}/a/{action}', headers={'If-Match': '"1"'})

    assert response.status_code == 401


@pytest.mark.parametrize('action', ['complete', 'reopen'])
def test_a_status_change_with_a_dead_session_is_refused(attached: Context, dead_token: str, action: str):
    headers = {'If-Match': '"1"', **session_cookie(dead_token)}

    response = TestClient(app).post(f'{TASKS}/a/{action}', headers=headers)

    assert response.status_code == 401


async def delete(calcify: Calcify, held: Task, etag: str | None = None) -> httpx2.Response:
    """``DELETE`` of ``held``, at its own ETag unless given another."""
    return await calcify.client.delete(f'{TASKS}/{held.uid}', headers={'If-Match': held.etag if etag is None else etag})


def test_deleting_an_open_task_removes_it(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify)
        async with calcify.state.subscribe() as subscription:
            response = await delete(calcify, held)

            assert response.status_code == 204
            assert response.content == b''
            assert await calcify.held() == ()
            assert await pending(subscription) == [TaskDeleted(held)]

    run(test)


def test_deleting_at_a_stale_etag_is_refused(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify)

        response = await delete(calcify, held, etag='"stale"')

        assert response.status_code == 412
        assert await calcify.held() == (held,)

    run(test)


@pytest.mark.parametrize(
    'finished', [DONE, task('a', status=TaskStatus.CANCELLED)], ids=['completed task', 'cancelled task']
)
def test_a_finished_task_cannot_be_deleted(run: Callable[[Test], None], finished: Task):
    async def test(calcify: Calcify):
        held = await holding(calcify, finished)

        current = await delete(calcify, held)
        stale = await delete(calcify, held, etag='"stale"')

        assert (current.status_code, stale.status_code) == (409, 412)
        assert await calcify.held() == (held,)

    run(test)


def test_deleting_without_if_match_is_refused_before_the_task_is_looked_up(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        response = await calcify.client.delete(f'{TASKS}/nothing')

        assert response.status_code == 422

    run(test)


@pytest.mark.parametrize('path', [f'{NOWHERE}/a', f'{TASKS}/nothing'], ids=['unknown list', 'unknown uid'])
def test_deleting_an_unknown_task_is_not_found(run: Callable[[Test], None], path: str):
    async def test(calcify: Calcify):
        held = await holding(calcify)

        response = await calcify.client.delete(path, headers={'If-Match': held.etag})

        assert response.status_code == 404

    run(test)


def test_deleting_a_task_another_client_deleted_is_refused_once(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify)
        async with calcify.state.subscribe() as subscription:
            calcify.store.remove(CHORES.id, held.uid)

            first = await delete(calcify, held)
            second = await delete(calcify, held)

            assert (first.status_code, second.status_code) == (412, 404)
            assert await pending(subscription) == [TaskDeleted(held)]

    run(test)


def test_a_delete_that_another_client_beat_is_refused(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify)
        async with calcify.state.subscribe() as subscription:
            theirs = calcify.store.put(replace(held, summary='Theirs'))

            response = await delete(calcify, held)

            assert response.status_code == 412
            assert await pending(subscription) == [TaskUpdated(held, theirs)]
            assert await calcify.held() == (theirs,)

    run(test)


def test_deleting_an_instance_deletes_that_task_alone(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify, replace(task('a'), template_id='water-plants'))
        other = await holding(calcify, task('b'))

        response = await delete(calcify, held)

        assert response.status_code == 204
        assert await calcify.held() == (other,)

    run(test)


def test_a_delete_the_store_fails_keeps_the_task(attached: Context):
    async def main():
        store = WatchedStore()
        async with serving_tasks(attached, store) as (client, state):
            held = await state.create(task('a'))
            store.write_failure = StoreError('down')
            async with state.subscribe() as subscription:
                response = await client.delete(f'{TASKS}/{held.uid}', headers={'If-Match': held.etag})

                assert response.status_code == 502
                assert await pending(subscription) == []
                assert store.writes == ['create', 'delete']
            async with state.subscribe() as subscription:
                assert subscription.open_tasks == (held,)

    asyncio.run(main())


def test_deleting_needs_a_session():
    response = TestClient(app).delete(f'{TASKS}/a', headers={'If-Match': '"1"'})

    assert response.status_code == 401


def test_deleting_with_a_dead_session_is_refused(attached: Context, dead_token: str):
    headers = {'If-Match': '"1"', **session_cookie(dead_token)}

    response = TestClient(app).delete(f'{TASKS}/a', headers=headers)

    assert response.status_code == 401


LATER = '2027-01-12'
UNWRITABLE = '0001-01-01T00:00:00+05:00'
"""A valid body that names a time with no UTC form."""


async def postpone(calcify: Calcify, held: Task, due: str, headers: dict[str, str] | None = None) -> httpx2.Response:
    return await calcify.client.post(f'{TASKS}/{held.uid}/postpone', json={'due': due}, headers=headers)


@pytest.mark.parametrize('template_id', [None, 'bins'], ids=['one-off', 'instance'])
@pytest.mark.parametrize(
    ('due', 'expected'),
    [
        # due at 20:00 on 1 January for the household, and moved to that time on the 12th
        (LATER, datetime(2027, 1, 13, 4, tzinfo=UTC)),
        ('2027-01-12T09:00:00-08:00', datetime(2027, 1, 12, 17, tzinfo=UTC)),
    ],
    ids=['to a day', 'to a time'],
)
def test_postponing_a_task_moves_its_due_date(
    run: Callable[[Test], None], template_id: str | None, due: str, expected: date
):
    async def test(calcify: Calcify):
        held = await holding(calcify, replace(FULL, start=None, template_id=template_id))
        async with calcify.state.subscribe() as subscription:
            response = await postpone(calcify, held, due)

            assert response.status_code == 200
            (stored,) = await calcify.held()
            assert response.json() == {'list_id': CHORES.id, 'uid': held.uid, 'etag': stored.etag}
            assert stored.etag != held.etag
            assert stored == replace(held, due=expected, etag=stored.etag)
            (change,) = await pending(subscription)
            assert change == TaskUpdated(held, stored)
            assert isinstance(change_event(change), TaskUpsertedEvent)

    run(test)


def test_postponing_an_instance_leaves_its_template(run: Callable[[Test], None], attached: Context):
    template = replace(a_template(), schedule=CalendarSchedule('FREQ=WEEKLY;BYDAY=TU', date(2027, 1, 5)))
    attached.database.add_template(template)

    async def test(calcify: Calcify):
        held = await holding(calcify, replace(task('a'), template_id=template.id))
        async with attached.templates.subscribe() as templates:
            response = await postpone(calcify, held, LATER)

            assert response.status_code == 200
            # The next template change is one made now, so none came before it.
            marker = a_template('marker')
            await attached.templates.add(marker)
            assert await anext(templates.changes) == TemplateAdded(marker)
        assert attached.database.template(template.id) == template

    run(test)


def test_a_postponed_start_follows_the_due_date_on_the_households_calendar(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        # 23:30 on 5 January for the household, and already 6 January in UTC. The move is one day back, not two.
        held = await holding(
            calcify,
            replace(
                task('a'),
                due=datetime(2027, 1, 5, 23, 30, tzinfo=TIMEZONE),
                start=datetime(2027, 1, 5, 8, tzinfo=TIMEZONE),
            ),
        )

        response = await postpone(calcify, held, '2027-01-04T09:00:00-08:00')

        assert response.status_code == 200
        (stored,) = await calcify.held()
        assert stored.start == datetime(2027, 1, 4, 8, tzinfo=TIMEZONE)

    run(test)


def test_postponing_to_the_due_date_it_has_writes_nothing(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify, replace(task('a'), due=date(2027, 1, 12)))
        async with calcify.state.subscribe() as subscription:
            response = await postpone(calcify, held, LATER)

            assert response.status_code == 200
            assert response.json()['etag'] == held.etag
            assert await pending(subscription) == []
            assert await calcify.held() == (held,)

    run(test)


def test_a_day_with_no_writable_time_of_day_is_refused_by_name(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify, replace(task('a'), due=datetime(2027, 1, 5, 23, tzinfo=TIMEZONE)))

        response = await postpone(calcify, held, '9999-12-31')

        assert response.status_code == 422
        assert response.json()['detail'].endswith(': 9999-12-31')
        assert await calcify.held() == (held,)

    run(test)


@pytest.mark.parametrize('due', [LATER, UNWRITABLE], ids=['valid', 'unwritable'])
@pytest.mark.parametrize(
    'finished', [DONE, task('a', status=TaskStatus.CANCELLED)], ids=['completed task', 'cancelled task']
)
def test_a_finished_task_cannot_be_postponed(run: Callable[[Test], None], finished: Task, due: str):
    async def test(calcify: Calcify):
        held = await holding(calcify, finished)

        response = await postpone(calcify, held, due)

        assert response.status_code == 409
        assert await calcify.held() == (held,)

    run(test)


@pytest.mark.parametrize('due', [LATER, UNWRITABLE], ids=['valid', 'unwritable'])
@pytest.mark.parametrize('path', [f'{NOWHERE}/a', f'{TASKS}/nothing'], ids=['unknown list', 'unknown uid'])
def test_postponing_an_unknown_task_is_not_found(run: Callable[[Test], None], path: str, due: str):
    async def test(calcify: Calcify):
        _ = await holding(calcify)

        response = await calcify.client.post(f'{path}/postpone', json={'due': due})

        assert response.status_code == 404

    run(test)


def test_a_postponement_that_cannot_be_written_is_not_published(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify)
        async with calcify.state.subscribe() as subscription:
            response = await postpone(calcify, held, UNWRITABLE)

            assert response.status_code == 422
            assert await pending(subscription) == []
            assert await calcify.held() == (held,)

    run(test)


@pytest.mark.parametrize(
    ('refusal', 'code'),
    [(UnwritableTask('no'), 422), (StoreError('down'), 502), (Conflict('changed again'), 409)],
    ids=['unwritable', 'store error', 'refused three times'],
)
def test_a_postponement_the_store_refuses_is_not_published(attached: Context, refusal: Exception, code: int):
    async def main():
        store = WatchedStore()
        async with serving_tasks(attached, store) as (client, state):
            _ = await state.create(task('a'))
            store.write_failure = refusal
            async with state.subscribe() as subscription:
                response = await client.post(f'{TASKS}/a/postpone', json={'due': LATER})

                assert response.status_code == code
                assert await pending(subscription) == []
                attempts = 3 if isinstance(refusal, Conflict) else 1
                assert store.writes == ['create', *['update'] * attempts]

    asyncio.run(main())


def test_postponing_ignores_if_match(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify)

        response = await postpone(calcify, held, LATER, {'If-Match': '"stale"'})

        assert response.status_code == 200

    run(test)


def test_a_postponement_is_reapplied_to_another_clients_change(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify, replace(task('a'), due=date(2027, 1, 5), start=date(2027, 1, 4)))
        theirs = calcify.store.put(replace(held, summary='Theirs', start=date(2027, 1, 3)))

        response = await postpone(calcify, held, LATER)

        assert response.status_code == 200
        (stored,) = await calcify.held()
        expected = replace(theirs, due=date(2027, 1, 12), start=date(2027, 1, 10), etag=response.json()['etag'])
        assert stored == expected

    run(test)


def test_a_task_another_client_completed_cannot_be_postponed(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify)
        theirs = calcify.store.put(replace(DONE, etag=held.etag))

        response = await postpone(calcify, held, LATER)

        assert response.status_code == 409
        assert await calcify.held() == (theirs,)

    run(test)


def test_postponing_a_task_another_client_deleted_is_not_found(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        held = await holding(calcify)
        calcify.store.remove(CHORES.id, held.uid)

        response = await postpone(calcify, held, LATER)

        assert response.status_code == 404

    run(test)


def test_postponing_needs_a_session():
    response = TestClient(app).post(f'{TASKS}/a/postpone', json={'due': LATER})

    assert response.status_code == 401


def test_postponing_with_a_dead_session_is_refused(attached: Context, dead_token: str):
    response = TestClient(app).post(f'{TASKS}/a/postpone', json={'due': LATER}, headers=session_cookie(dead_token))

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
        (InvalidSchedule('never'), False, 422),
        (UnknownId('who'), False, 422),
        (StoreError('down'), True, 502),
    ],
)
def test_each_refusal_has_its_status(refusal: Exception, takes_if_match: bool, code: int):
    with pytest.raises(HTTPException) as answer, answering_refusals(takes_if_match=takes_if_match):
        raise refusal

    assert (answer.value.status_code, answer.value.detail) == (code, str(refusal))


def test_a_missing_template_is_a_404():
    with pytest.raises(HTTPException) as answer, answering_refusals(takes_if_match=False):
        raise NoSuchTemplate('bins')

    assert (answer.value.status_code, answer.value.detail) == (404, 'No such template')


def test_another_value_error_is_left_alone():
    with pytest.raises(ValueError, match='a bug'), answering_refusals(takes_if_match=True):
        raise ValueError('a bug')
