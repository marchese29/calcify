"""Starting a template, over a local copy of an in-memory store."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time
from typing import Any
from uuid import UUID

import httpx2
import pytest
from fastapi.testclient import TestClient

from calcify.api import Context
from calcify.app import app
from calcify.db import Identity
from calcify.model.changes import TaskAdded, TemplateAdded, TemplateStarted
from calcify.model.duration import CalendarDuration
from calcify.model.ports import StoreError, UnwritableTask
from calcify.model.tasks import Alarm, DueDate, Task
from calcify.model.templates import (
    AfterCompletionSchedule,
    AssigneeRule,
    CalendarSchedule,
    DueRule,
    DueWindow,
    FixedAssignee,
    NoAssignee,
    NoDeadline,
    NoSchedule,
    RotationAssignee,
    SameDay,
    Schedule,
    Template,
    WeekendRule,
)
from calcify.state import State
from tests.state.helpers import CHORES, ERRANDS, WatchedStore, pending
from tests.support.account import TIMEZONE
from tests.support.api import a_template, serving_tasks, session_cookie
from tests.support.clock import Clock

ALARM = Alarm(CalendarDuration.parse('PT15M'))
P4D = AfterCompletionSchedule(CalendarDuration.parse('P4D'))
TUESDAYS = CalendarSchedule('FREQ=WEEKLY;BYDAY=TU', date(2027, 1, 5))

A_WEEK = DueWindow(CalendarDuration(days=7))
BINS = a_template()
"""In ``CHORES``, with no schedule and no deadline."""
FULL = replace(
    BINS,
    id='full',
    description='Both of them',
    priority=3,
    categories=('home', 'outside'),
    alarm=ALARM,
    schedule=P4D,
    due_rule=SameDay(),
)
"""Sets every field that an instance takes from its template."""
HOMELESS = replace(BINS, id='homeless', list_id='nowhere')
"""Its own list is gone."""

EARLIER = datetime(2027, 1, 13, tzinfo=UTC)
LATER = datetime(2027, 1, 14, tzinfo=UTC)

# The clock starts at midnight of Friday 2027-01-15 in the household's timezone.
TODAY = date(2027, 1, 15)


@dataclass
class Calcify:
    """The app, and the other ends of its local copy."""

    context: Context
    client: httpx2.AsyncClient
    state: State
    store: WatchedStore

    async def held(self) -> tuple[Task, ...]:
        """What the store holds, in either list."""
        return (*(await self.store.load(CHORES.id)).tasks, *(await self.store.load(ERRANDS.id)).tasks)

    async def post(self, template: Template, body: dict[str, Any]) -> httpx2.Response:
        if self.context.database.template(template.id) is None:
            self.context.database.add_template(template)
        return await self.client.post(f'/api/templates/{template.id}/instances', json=body)

    async def start(self, template: Template, body: dict[str, Any] | None = None) -> Task:
        """Starts the template, and gives the task as stored, which the answer must name."""
        response = await self.post(template, body or {})

        assert response.status_code == 201, response.text
        written = response.json()
        (stored,) = [held for held in await self.held() if held.uid == written['uid']]
        assert written == {'list_id': stored.list_id, 'uid': stored.uid, 'etag': stored.etag}
        return stored

    async def refused(self, template: Template, body: dict[str, Any], status: int):
        """The request gets ``status``, and nothing is stored or published."""
        async with self.state.subscribe() as subscription:
            response = await self.post(template, body)

            assert response.status_code == status, response.text
            assert await pending(subscription) == []
        assert await self.held() == ()


type Test = Callable[[Calcify], Awaitable[None]]


@pytest.fixture
def run(attached: Context, clock: Clock) -> Callable[[Test], None]:
    """Runs a test on one event loop. The members are ``dan``, who is signed in, ``sam`` and the removed ``gone``."""

    def run(test: Test):
        async def main():
            context = replace(attached, clock=clock)
            _ = context.database.sign_in(Identity('sub-2', 'Sam'))
            _ = context.database.remove_member(context.database.sign_in(Identity('sub-3', 'Gone')).member.id)
            store = WatchedStore()
            async with serving_tasks(context, store) as (client, state):
                await test(Calcify(context, client, state, store))

        asyncio.run(main())

    return run


def test_an_instance_takes_its_fields_from_the_template(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        stored = await calcify.start(FULL)

        assert UUID(stored.uid).version == 4
        assert stored == Task(
            list_id=CHORES.id,
            uid=stored.uid,
            etag=stored.etag,
            summary=FULL.summary,
            description='Both of them',
            due=TODAY,
            priority=3,
            categories=('home', 'outside'),
            alarm=ALARM,
            template_id=FULL.id,
        )

    run(test)


ROTATION = RotationAssignee(('sam', 'dan'))


@pytest.mark.parametrize('body', [{}, {'assignee': None}], ids=['empty', 'null'])
@pytest.mark.parametrize(
    ('rule', 'assignee'),
    [
        pytest.param(FixedAssignee('sam'), 'sam', id='fixed'),
        pytest.param(FixedAssignee('gone'), None, id='fixed, removed'),
        pytest.param(ROTATION, 'sam', id='the first of a rotation'),
        pytest.param(RotationAssignee(('gone', 'dan')), 'dan', id='past a removed member'),
        pytest.param(NoAssignee(), None, id='nobody'),
    ],
)
def test_the_rule_says_who_a_started_instance_goes_to(
    run: Callable[[Test], None], body: dict[str, Any], rule: AssigneeRule, assignee: str | None
):
    async def test(calcify: Calcify):
        assert (await calcify.start(replace(BINS, assignee=rule), body)).assignee == assignee

    run(test)


def test_a_named_assignee_wins_and_the_next_turn_counts_from_it(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        template = replace(BINS, assignee=ROTATION)

        assert (await calcify.start(template, {'assignee': 'dan'})).assignee == 'dan'
        assert (await calcify.start(template)).assignee == 'sam'

    run(test)


def test_an_instance_made_to_do_once_is_marked(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        async with calcify.state.subscribe() as subscription:
            stored = await calcify.start(FULL, {'one_time': True})

            assert (stored.one_time, stored.template_id, stored.summary, stored.prev_uid) == (
                True,
                FULL.id,
                FULL.summary,
                None,
            )
            assert await pending(subscription) == [TaskAdded(stored)]

    run(test)


@pytest.mark.parametrize('body', [{}, {'one_time': False}, {'one_time': None}], ids=['absent', 'false', 'null'])
def test_an_instance_is_ordinary_unless_asked_for_once(run: Callable[[Test], None], body: dict[str, Any]):
    async def test(calcify: Calcify):
        assert not (await calcify.start(BINS, body)).one_time

    run(test)


@pytest.mark.parametrize(
    ('rule', 'due'),
    [
        pytest.param(SameDay(), TODAY, id='same day'),
        pytest.param(A_WEEK, date(2027, 1, 22), id='a window'),
        pytest.param(NoDeadline(), None, id='no deadline'),
    ],
)
@pytest.mark.parametrize('schedule', [NoSchedule(), TUESDAYS, P4D], ids=['none', 'calendar', 'after completion'])
def test_an_instance_made_to_do_once_is_due_by_the_rule_from_today(
    run: Callable[[Test], None], schedule: Schedule, rule: DueRule, due: date | None
):
    async def test(calcify: Calcify):
        template = replace(BINS, schedule=schedule, due_rule=rule, alarm=ALARM)

        stored = await calcify.start(template, {'one_time': True})

        assert (stored.due, stored.alarm) == (due, None if due is None else ALARM)

    run(test)


def test_doing_a_chore_once_does_not_use_up_a_turn(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        template = replace(BINS, assignee=ROTATION)
        ordinary = Task(CHORES.id, 'ordinary', '', 'Bins', template_id=BINS.id, assignee='sam', created=EARLIER)
        _ = await calcify.state.create(ordinary)
        _ = await calcify.state.create(replace(ordinary, uid='once', assignee='dan', one_time=True, created=LATER))

        assert (await calcify.start(template, {'one_time': True})).assignee == 'dan'
        assert (await calcify.start(template)).assignee == 'dan'

    run(test)


def test_deleting_the_newest_instance_gives_its_turn_back(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        template = replace(BINS, assignee=ROTATION)
        older = Task(CHORES.id, 'older', '', 'Bins', template_id=BINS.id, assignee='sam', created=EARLIER)
        _ = await calcify.state.create(older)
        newer = await calcify.state.create(replace(older, uid='newer', assignee='dan', created=LATER))

        response = await calcify.client.delete(
            f'/api/lists/{CHORES.id}/tasks/{newer.uid}', headers={'If-Match': newer.etag}
        )

        assert response.status_code == 204, response.text
        assert (await calcify.start(template)).assignee == 'dan'

    run(test)


@pytest.mark.parametrize(
    ('body', 'list_id', 'due', 'assignee'),
    [
        pytest.param({'list_id': None, 'due': None, 'assignee': None}, CHORES.id, TODAY, None, id='null'),
        pytest.param({'list_id': ERRANDS.id}, ERRANDS.id, TODAY, None, id='list'),
        pytest.param({'due': '2027-03-01'}, CHORES.id, date(2027, 3, 1), None, id='day'),
        pytest.param(
            {'due': '2027-03-01T09:30:00Z'}, CHORES.id, datetime(2027, 3, 1, 9, 30, tzinfo=UTC), None, id='time'
        ),
        pytest.param({'assignee': 'sam'}, CHORES.id, TODAY, 'sam', id='assignee'),
        pytest.param(
            {'list_id': ERRANDS.id, 'due': '2027-01-02', 'assignee': 'sam'},
            ERRANDS.id,
            date(2027, 1, 2),
            'sam',
            id='all, due in the past',
        ),
        pytest.param(
            {'one_time': True, 'list_id': ERRANDS.id, 'due': '2027-01-02', 'assignee': 'sam'},
            ERRANDS.id,
            date(2027, 1, 2),
            'sam',
            id='all, to do once',
        ),
    ],
)
def test_what_the_body_names_is_used(
    run: Callable[[Test], None], body: dict[str, Any], list_id: str, due: DueDate, assignee: str | None
):
    async def test(calcify: Calcify):
        stored = await calcify.start(FULL, body)

        assert (stored.list_id, stored.due, stored.assignee) == (list_id, due, assignee)

    run(test)


@pytest.mark.parametrize(
    ('schedule', 'rule', 'today', 'due'),
    [
        pytest.param(NoSchedule(), SameDay(), TODAY, TODAY, id='no schedule'),
        pytest.param(NoSchedule(), A_WEEK, TODAY, date(2027, 1, 22), id='no schedule, a window'),
        pytest.param(NoSchedule(), NoDeadline(), TODAY, None, id='no deadline'),
        pytest.param(TUESDAYS, NoDeadline(), TODAY, None, id='no deadline, calendar'),
        pytest.param(P4D, SameDay(), TODAY, TODAY, id='after completion'),
        pytest.param(
            replace(P4D, time=time(19, 30)),
            SameDay(),
            TODAY,
            datetime(2027, 1, 15, 19, 30, tzinfo=TIMEZONE),
            id='after completion, at a time',
        ),
        pytest.param(TUESDAYS, SameDay(), date(2027, 1, 19), date(2027, 1, 19), id='on a day of the pattern'),
        pytest.param(TUESDAYS, SameDay(), TODAY, date(2027, 1, 19), id='on another day'),
        pytest.param(TUESDAYS, A_WEEK, TODAY, date(2027, 1, 26), id='a window'),
        pytest.param(
            replace(TUESDAYS, starts=date(2027, 2, 1)), SameDay(), TODAY, date(2027, 2, 2), id='not started yet'
        ),
    ],
)
def test_the_schedule_and_the_due_rule_give_the_due_date(
    run: Callable[[Test], None], clock: Clock, schedule: Schedule, rule: DueRule, today: date, due: DueDate | None
):
    async def test(calcify: Calcify):
        clock.now = datetime.combine(today, time(12), TIMEZONE).timestamp()

        assert (await calcify.start(replace(BINS, schedule=schedule, due_rule=rule))).due == due

    run(test)


@pytest.mark.parametrize(
    ('now', 'due'),
    [('2027-01-15T07:59:59Z', date(2027, 1, 14)), ('2027-01-15T08:00:00Z', date(2027, 1, 15))],
)
def test_today_is_the_households_day(run: Callable[[Test], None], clock: Clock, now: str, due: date):
    async def test(calcify: Calcify):
        clock.now = datetime.fromisoformat(now).timestamp()

        assert (await calcify.start(replace(BINS, schedule=P4D, due_rule=SameDay()))).due == due

    run(test)


@pytest.mark.parametrize(
    ('body', 'alarm'),
    [pytest.param({'due': '2027-01-20'}, ALARM, id='due date from the body'), pytest.param({}, None, id='no due date')],
)
def test_the_alarm_follows_the_due_date(run: Callable[[Test], None], body: dict[str, Any], alarm: Alarm | None):
    async def test(calcify: Calcify):
        assert (await calcify.start(replace(BINS, alarm=ALARM), body)).alarm == alarm

    run(test)


def test_starting_twice_gives_two_open_instances(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        first, second = await calcify.start(BINS), await calcify.start(BINS)

        assert first.uid != second.uid
        assert len(await calcify.held()) == 2
        assert first.is_open and second.is_open

    run(test)


def test_only_the_new_task_is_published(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        calcify.context.database.add_template(FULL)
        async with calcify.state.subscribe() as tasks, calcify.context.templates.subscribe() as templates:
            stored = await calcify.start(FULL)

            assert await pending(tasks) == [TaskAdded(stored)]
            # The next template change is one made now, so none came before it.
            marker = a_template('marker')
            await calcify.context.templates.add(marker)
            assert await anext(templates.changes) == TemplateAdded(marker)
        assert calcify.context.database.template(FULL.id) == FULL

    run(test)


@pytest.mark.parametrize('body', [{}, {'list_id': 'nowhere'}, {'assignee': 'nobody'}])
@pytest.mark.parametrize('deleted', [False, True], ids=['unknown', 'deleted'])
def test_a_template_that_is_not_there_is_not_found(run: Callable[[Test], None], body: dict[str, Any], deleted: bool):
    async def test(calcify: Calcify):
        if deleted:
            calcify.context.database.add_template(BINS)
            await calcify.context.templates.remove(BINS.id)

        response = await calcify.client.post(f'/api/templates/{BINS.id}/instances', json=body)

        assert response.status_code == 404
        assert await calcify.held() == ()

    run(test)


@pytest.mark.parametrize('body', [{'colour': 'red'}, {'due': '2027-01-02T09:30:00'}])
def test_a_wrong_shape_is_refused_before_the_template_is_looked_for(run: Callable[[Test], None], body: dict[str, Any]):
    async def test(calcify: Calcify):
        response = await calcify.client.post('/api/templates/nothing/instances', json=body)

        assert response.status_code == 422

    run(test)


@pytest.mark.parametrize(
    ('template', 'body'),
    [
        pytest.param(BINS, {'list_id': 'nowhere'}, id='unknown list'),
        pytest.param(BINS, {'assignee': 'nobody'}, id='unknown assignee'),
        pytest.param(BINS, {'assignee': 'gone'}, id='removed member'),
        pytest.param(HOMELESS, {}, id='list of the template is gone'),
    ],
)
def test_an_id_that_names_nothing_is_refused(run: Callable[[Test], None], template: Template, body: dict[str, Any]):
    async def test(calcify: Calcify):
        await calcify.refused(template, body, 422)

    run(test)


def test_a_template_whose_list_is_gone_starts_in_another(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        assert (await calcify.start(HOMELESS, {'list_id': ERRANDS.id})).list_id == ERRANDS.id

    run(test)


@pytest.mark.parametrize(
    ('failure', 'status'), [(UnwritableTask('no'), 422), (StoreError('down'), 502)], ids=['unwritable', 'store']
)
def test_a_write_that_fails(run: Callable[[Test], None], failure: Exception, status: int):
    async def test(calcify: Calcify):
        calcify.store.write_failure = failure

        await calcify.refused(BINS, {}, status)

    run(test)


FOURTH_SATURDAY = CalendarSchedule('FREQ=WEEKLY;INTERVAL=4;BYDAY=SA', None, weekend=WeekendRule.AFTER)
UNDATED = replace(BINS, schedule=FOURTH_SATURDAY, due_rule=SameDay())
# TODAY is a Friday: the next Saturday is the first date, and the weekend rule moves it to the Monday
DATED = replace(UNDATED, schedule=replace(FOURTH_SATURDAY, starts=date(2027, 1, 16)))


@pytest.mark.parametrize(
    ('body', 'due'),
    [({}, date(2027, 1, 18)), ({'due': '2027-01-20'}, date(2027, 1, 20))],
    ids=['by the schedule', 'due date from the body'],
)
def test_a_start_sets_the_first_date(run: Callable[[Test], None], body: dict[str, Any], due: date):
    async def test(calcify: Calcify):
        calcify.context.database.add_template(UNDATED)
        async with calcify.state.subscribe() as tasks, calcify.context.templates.subscribe() as templates:
            stored = await calcify.start(UNDATED, body)

            assert stored.due == due
            assert await pending(tasks) == [TaskAdded(stored)]
            assert await anext(templates.changes) == TemplateStarted(DATED)
        assert calcify.context.database.template(UNDATED.id) == DATED

    run(test)


def test_a_later_start_keeps_the_first_date(run: Callable[[Test], None], clock: Clock):
    async def test(calcify: Calcify):
        _ = await calcify.start(UNDATED)
        clock.now = datetime(2027, 1, 22, 12, tzinfo=TIMEZONE).timestamp()

        assert (await calcify.start(UNDATED)).due == date(2027, 2, 15)
        assert calcify.context.database.template(UNDATED.id) == DATED

    run(test)


@pytest.mark.parametrize(
    ('body', 'failure', 'status'),
    [
        pytest.param({'assignee': 'nobody'}, None, 422, id='unknown assignee'),
        pytest.param({'list_id': 'nowhere'}, None, 422, id='unknown list'),
        pytest.param({}, StoreError('down'), 502, id='the store fails'),
    ],
)
def test_a_start_that_fails_sets_no_first_date(
    run: Callable[[Test], None], body: dict[str, Any], failure: Exception | None, status: int
):
    async def test(calcify: Calcify):
        calcify.store.write_failure = failure
        async with calcify.context.templates.subscribe() as templates:
            await calcify.refused(UNDATED, body, status)

            marker = a_template('marker')
            await calcify.context.templates.add(marker)
            assert await anext(templates.changes) == TemplateAdded(marker)
        assert calcify.context.database.template(UNDATED.id) == UNDATED

    run(test)


def test_doing_a_chore_once_sets_no_first_date(run: Callable[[Test], None]):
    async def test(calcify: Calcify):
        once = await calcify.start(UNDATED, {'one_time': True})

        assert once.due == TODAY
        assert calcify.context.database.template(UNDATED.id) == UNDATED

        _ = await calcify.start(UNDATED)

        assert calcify.context.database.template(UNDATED.id) == DATED

    run(test)


BODIES = [pytest.param({}, id='valid'), pytest.param({'colour': 'red'}, id='wrong shape')]


@pytest.mark.parametrize('body', BODIES)
def test_starting_needs_a_session(attached: Context, body: dict[str, Any]):
    response = TestClient(app).post(f'/api/templates/{BINS.id}/instances', json=body)

    assert response.status_code == 401


@pytest.mark.parametrize('body', BODIES)
def test_starting_needs_a_live_session(attached: Context, dead_token: str, body: dict[str, Any]):
    client = TestClient(app, headers=session_cookie(dead_token))

    assert client.post(f'/api/templates/{BINS.id}/instances', json=body).status_code == 401
