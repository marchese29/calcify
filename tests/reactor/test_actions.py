"""What a completed instance's actions create and update, on a real local copy."""

import asyncio
import logging
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta

import pytest

from calcify.model.duration import CalendarDuration
from calcify.model.ports import Conflict, NotFound, StoreError, UnwritableTask
from calcify.model.schedules import postponed
from calcify.model.tasks import Alarm, DueDate, Member, Task, TaskStatus, TemplateId
from calcify.model.templates import (
    Action,
    ActionDue,
    AfterCompletionSchedule,
    CalendarSchedule,
    CreateAction,
    DueRule,
    DueWindow,
    FixedAssignee,
    InstanceChanges,
    NoDeadline,
    NoSchedule,
    OffsetDue,
    RotationAssignee,
    SameDay,
    Schedule,
    ScheduleDue,
    Template,
    UpdateAction,
    WeekendRule,
)
from calcify.reactor import Completion
from tests.reactor.helpers import (
    A_DAY_LATER,
    BIN_FIRST,
    EARLIER,
    LIMIT,
    NOON,
    RENAME,
    SAVED,
    RealActions,
    RefusingStore,
    World,
    complete_bin,
    create,
    follow_ups,
    made_from,
    real_world,
    started,
    task_actions,
)
from tests.state.helpers import CHORES, ERRANDS
from tests.support.account import TIMEZONE, warnings

BIN_FIRST_WITHOUT_A_TIME = '0e3fab71-23a6-51bd-a83c-ca9a75c60120'
"""As ``BIN_FIRST``, for a completion without a time."""

EVENING = datetime(2027, 1, 15, 7, 30, tzinfo=UTC)
"""The evening of the 14th in ``TIMEZONE``."""

ALARM = Alarm(CalendarDuration())
FOUR_HOURS = CalendarDuration(seconds=4 * 3600)
ONE_DAY = CalendarDuration(days=1)

ROTATION = RotationAssignee(('a', 'b', 'c'))


def completed_bin(completed: datetime | None = NOON, **fields: object) -> Task:
    """An instance of ``bins`` as its trigger sees it."""
    task = Task(CHORES.id, 'bin', '', 'bin', template_id='bins', status=TaskStatus.COMPLETED, completed=completed)
    return replace(task, **fields)


async def run_action(world: World, action: Action, completion: Completion, position: int = 0):
    for write in await task_actions(world).writes(action, position, completion):
        _ = await write.call()


async def made(action: CreateAction, instance: Task, *templates: Template, at: datetime | None = None) -> Task:
    """What the action creates when ``instance`` is completed."""
    world, _ = await real_world(*templates)
    at = at or instance.completed
    assert at is not None
    await run_action(world, action, Completion(instance, at))
    (task,) = world.state.tasks()
    return task


@pytest.mark.parametrize('created', ['bins', 'other'], ids=['its own template', 'another template'])
def test_the_new_instance_takes_the_fields_of_the_created_template(created: TemplateId):
    async def run():
        fields = replace(
            made_from(created),
            summary='Take out the bins',
            description='Both',
            priority=1,
            categories=('outside',),
        )

        task = await made(create(created), completed_bin(), fields)

        assert replace(task, etag='', uid='') == Task(
            CHORES.id,
            '',
            '',
            'Take out the bins',
            description='Both',
            priority=1,
            categories=('outside',),
            template_id=created,
            prev_uid='bin',
        )

    asyncio.run(run())


FOURTH_SATURDAY = CalendarSchedule('FREQ=WEEKLY;INTERVAL=4;BYDAY=SA', None, weekend=WeekendRule.AFTER)
# `NOON` is on Wednesday 2026-12-30: the next Saturday is the first date, and the weekend rule moves it to the Monday
FIRST_DATE = date(2027, 1, 2)


def undated(template_id: TemplateId) -> Template:
    return made_from(template_id, schedule=FOURTH_SATURDAY, due_rule=SameDay())


def dated(template_id: TemplateId) -> Template:
    return replace(undated(template_id), schedule=replace(FOURTH_SATURDAY, starts=FIRST_DATE))


@pytest.mark.parametrize('created', ['bins', 'other'], ids=['its own template', 'another template'])
@pytest.mark.parametrize(
    ('due', 'expected'),
    [(ScheduleDue(), date(2027, 1, 4)), (OffsetDue(ONE_DAY), date(2026, 12, 31))],
    ids=['by the schedule', 'at an offset'],
)
def test_a_create_sets_the_first_date(created: TemplateId, due: ActionDue, expected: date):
    async def run():
        world, _ = await real_world(undated(created))

        await run_action(world, create(created, due=due), Completion(completed_bin(), NOON))

        (task,) = world.state.tasks()
        assert task.due == expected
        assert world.definitions.started == [dated(created)]

    asyncio.run(run())


@pytest.mark.parametrize('restarted', [False, True], ids=['a retry', 'after a restart'])
def test_a_create_tried_again_on_a_later_day_counts_from_the_date_saved(restarted: bool):
    async def run():
        bins = replace(undated('bins'), on_completed=(create('bins'),))
        world, store = await real_world(bins)
        async with started(world):
            _ = await world.add('bin', 'bins')
            store.refusals = {'bins': StoreError('down')}
            _ = await world.complete('bin')
            await world.settle()
            assert follow_ups(world) == {}
            [saved] = world.definitions.started
            store.refusals = {}
            world.now = A_DAY_LATER
            if not restarted:
                await world.sync()
        if restarted:
            world.actions = RealActions(world)
            async with started(world):
                await world.settle()

        assert follow_ups(world)['bins'].due == date(2027, 1, 4)
        assert world.definitions.started == [saved]

    asyncio.run(run())


def test_a_schedule_edited_before_the_date_is_saved_gives_both_dates():
    async def run():
        world, _ = await real_world(undated('bins'))
        fridays = replace(undated('bins'), schedule=CalendarSchedule('FREQ=WEEKLY;BYDAY=FR', None))
        world.definitions.before_first_date = lambda: world.definitions.add(fridays)

        await run_action(world, create('bins'), Completion(completed_bin(), NOON))

        (task,) = world.state.tasks()
        assert task.due == date(2027, 1, 1)
        assert world.definitions.templates['bins'].schedule == replace(fridays.schedule, starts=date(2027, 1, 1))

    asyncio.run(run())


def test_a_template_deleted_before_the_date_is_saved_writes_nothing():
    async def run():
        world, _ = await real_world(undated('bins'))
        world.definitions.before_first_date = lambda: world.definitions.templates.clear()

        with pytest.raises(NotFound):
            await run_action(world, create('bins'), Completion(completed_bin(), NOON))

        assert world.state.tasks() == ()

    asyncio.run(run())


def test_two_creates_of_one_completion_set_one_first_date():
    async def run():
        world, _ = await real_world(undated('bins'))
        completion = Completion(completed_bin(), NOON)

        for position in (0, 1):
            await run_action(world, create('bins'), completion, position)

        assert [task.due for task in world.state.tasks()] == [date(2027, 1, 4)] * 2
        assert world.definitions.started == [dated('bins')]

    asyncio.run(run())


@pytest.mark.parametrize(
    ('completed', 'uid'),
    [(NOON, BIN_FIRST), (None, BIN_FIRST_WITHOUT_A_TIME)],
    ids=['with a time', 'without a time'],
)
def test_the_uid_is_derived_from_the_completion(completed: datetime | None, uid: str):
    async def run():
        task = await made(create('bins'), completed_bin(completed), made_from('bins'), at=NOON)

        assert task.uid == uid

    asyncio.run(run())


@pytest.mark.parametrize(
    ('instance', 'position', 'same'),
    [
        pytest.param(completed_bin(uid='other'), 0, False, id='another instance'),
        pytest.param(completed_bin(), 1, False, id='another position'),
        pytest.param(completed_bin(NOON + timedelta(seconds=1)), 0, False, id='another time'),
        pytest.param(completed_bin(NOON.astimezone(TIMEZONE)), 0, True, id='the time in another timezone'),
    ],
)
def test_what_the_uid_depends_on(instance: Task, position: int, same: bool):
    async def run():
        world, _ = await real_world(made_from('bins'))

        await run_action(world, create('bins'), Completion(instance, NOON), position)

        assert [task.uid == BIN_FIRST for task in world.state.tasks()] == [same]

    asyncio.run(run())


def test_two_equal_actions_make_two_instances():
    async def run():
        world, _ = await real_world(made_from('bins', create('bins'), create('bins')))
        async with started(world):
            await complete_bin(world)

            assert [task.prev_uid for task in world.state.tasks() if task.is_open] == ['bin', 'bin']

    asyncio.run(run())


@pytest.mark.parametrize(
    ('named', 'expected'), [(None, ERRANDS.id), (CHORES.id, CHORES.id)], ids=["the template's", "the action's"]
)
def test_the_list_of_the_new_instance(named: str | None, expected: str):
    async def run():
        other = replace(made_from('other'), list_id=ERRANDS.id)

        task = await made(create('other', list_id=named), completed_bin(), other)

        assert task.list_id == expected

    asyncio.run(run())


A_WEEK = DueWindow(CalendarDuration(days=7))
EVERY_FOUR_DAYS = AfterCompletionSchedule(CalendarDuration(days=4))


@pytest.mark.parametrize(
    ('schedule', 'rule', 'due', 'expected'),
    [
        pytest.param(
            NoSchedule(),
            A_WEEK,
            OffsetDue(FOUR_HOURS),
            datetime(2027, 1, 15, 3, 30, tzinfo=TIMEZONE),
            id='hours after, whatever the rule',
        ),
        pytest.param(NoSchedule(), NoDeadline(), OffsetDue(ONE_DAY), date(2027, 1, 15), id='a day after'),
        pytest.param(EVERY_FOUR_DAYS, SameDay(), ScheduleDue(), date(2027, 1, 18), id='after completion'),
        pytest.param(EVERY_FOUR_DAYS, A_WEEK, ScheduleDue(), date(2027, 1, 25), id='a window'),
        pytest.param(NoSchedule(), SameDay(), ScheduleDue(), date(2027, 1, 14), id='no schedule'),
        pytest.param(EVERY_FOUR_DAYS, NoDeadline(), ScheduleDue(), None, id='no deadline'),
    ],
)
@pytest.mark.parametrize('created', ['bins', 'other'], ids=['its own template', 'another template'])
def test_when_the_new_instance_is_due(
    created: TemplateId, schedule: Schedule, rule: DueRule, due: ActionDue, expected: DueDate | None
):
    async def run():
        template = replace(made_from(created, schedule=schedule, due_rule=rule), alarm=ALARM)

        task = await made(create(created, due=due), completed_bin(EVENING), template)

        assert (task.due, task.alarm) == (expected, None if expected is None else ALARM)

    asyncio.run(run())


@pytest.mark.parametrize(
    ('created', 'expected'),
    [('bins', date(2027, 1, 26)), ('other', date(2027, 1, 19))],
    ids=['its own template', 'another template'],
)
def test_a_calendar_schedule_skips_the_previous_due_day_of_its_own_template(created: TemplateId, expected: date):
    async def run():
        tuesdays = CalendarSchedule('FREQ=WEEKLY;BYDAY=TU', date(2027, 1, 5))
        monday = datetime(2027, 1, 18, 20, tzinfo=UTC)
        instance = completed_bin(monday, due=date(2027, 1, 19))

        task = await made(create(created), instance, made_from(created, schedule=tuesdays, due_rule=SameDay()))

        assert task.due == expected

    asyncio.run(run())


@pytest.mark.parametrize(
    ('postponed_to', 'completed', 'expected'),
    [
        (date(2027, 1, 27), date(2027, 1, 20), date(2027, 2, 2)),
        (date(2027, 1, 21), date(2027, 1, 21), date(2027, 1, 26)),
    ],
    ids=['past the next point', 'short of the next point'],
)
def test_the_next_instance_counts_from_a_postponed_due_date(postponed_to: date, completed: date, expected: date):
    async def run():
        tuesdays = CalendarSchedule('FREQ=WEEKLY;BYDAY=TU', date(2027, 1, 5))
        bins = made_from('bins', create('bins'), schedule=tuesdays, due_rule=SameDay())
        world, _ = await real_world(bins)
        async with started(world):
            _ = await world.add('bin', 'bins', due=date(2027, 1, 19))
            _ = await world.state.change(
                CHORES.id, 'bin', lambda task: postponed(task, postponed_to, TIMEZONE), if_match=None
            )
            _ = await world.complete('bin', datetime.combine(completed, time(12), TIMEZONE))
            await world.settle()

            assert follow_ups(world)['bins'].due == expected
            assert world.definitions.templates['bins'] == bins

    asyncio.run(run())


@pytest.mark.parametrize(
    ('at', 'expected'),
    [(EVENING, date(2027, 1, 18)), (EVENING + timedelta(days=2), date(2027, 1, 20))],
    ids=['seen at once', 'seen later'],
)
def test_a_completion_without_a_time_is_due_from_when_it_counts(at: datetime, expected: date):
    async def run():
        schedule = AfterCompletionSchedule(CalendarDuration(days=4))

        bins = made_from('bins', schedule=schedule, due_rule=SameDay())

        task = await made(create('bins'), completed_bin(None), bins, at=at)

        assert (task.uid, task.due) == (BIN_FIRST_WITHOUT_A_TIME, expected)

    asyncio.run(run())


@pytest.mark.parametrize(
    ('rule', 'due', 'alarm'),
    [
        pytest.param(SameDay(), ScheduleDue(), ALARM, id='due by the schedule'),
        pytest.param(NoDeadline(), OffsetDue(FOUR_HOURS), ALARM, id='due by an offset'),
        pytest.param(NoDeadline(), ScheduleDue(), None, id='not due'),
    ],
)
def test_the_alarm_is_copied_only_with_a_due_date(rule: DueRule, due: ActionDue, alarm: Alarm | None):
    async def run():
        alarmed = replace(made_from('bins', schedule=AfterCompletionSchedule(ONE_DAY), due_rule=rule), alarm=ALARM)

        task = await made(create('bins', due=due), completed_bin(), alarmed)

        assert task.alarm == alarm

    asyncio.run(run())


@pytest.mark.parametrize('created', ['bins', 'other'], ids=['its own template', 'another template'])
def test_a_rotation_counts_from_the_newest_instance_as_it_is_held(created: TemplateId):
    async def run():
        # the rule is that of the template the instance is made from, not of the one with the action
        templates = {
            'other': made_from('other'),
            'bins': replace(made_from('bins', create(created)), assignee=FixedAssignee('a')),
        }
        templates[created] = replace(templates[created], assignee=ROTATION)
        world, _ = await real_world(*templates.values())
        async with started(world):
            _ = await world.add('bin', 'bins', assignee='a')
            newest = 'bin' if created == 'bins' else 'last'
            if newest != 'bin':
                _ = await world.add(newest, created, assignee='a')
            _ = await world.change(newest, assignee='b')
            _ = await world.complete('bin')
            await world.settle()

            assert follow_ups(world)[created].assignee == 'c'

    asyncio.run(run())


def test_completing_an_older_instance_gives_the_turn_after_the_newest():
    async def run():
        world, _ = await real_world(replace(made_from('bins', create('bins')), assignee=ROTATION))
        async with started(world):
            _ = await world.add('bin', 'bins', assignee='a', created=EARLIER)
            _ = await world.add('newer', 'bins', assignee='b', created=NOON)
            _ = await world.complete('bin')
            await world.settle()

            assert follow_ups(world)['bins'].assignee == 'c'

    asyncio.run(run())


def test_completing_again_after_an_un_completion_gives_the_same_turn():
    async def run():
        world, _ = await real_world(replace(made_from('bins', create('bins')), assignee=ROTATION))
        async with started(world):
            await complete_bin(world, assignee='a')
            assert follow_ups(world)['bins'].assignee == 'b'
            _ = await world.reopen('bin')
            await world.settle()
            assert follow_ups(world) == {}

            _ = await world.complete('bin')
            await world.settle()

            assert follow_ups(world)['bins'].assignee == 'b'

    asyncio.run(run())


def test_a_retried_create_reads_the_newest_instance_again():
    async def run():
        world, store = await real_world(replace(made_from('bins', create('bins')), assignee=ROTATION))
        async with started(world):
            _ = await world.add('bin', 'bins', assignee='a')
            store.refusals['bins'] = StoreError('down')
            _ = await world.complete('bin')
            await world.settle()
            _ = await world.change('bin', assignee='b')
            store.refusals.clear()

            await world.sync()

            assert follow_ups(world)['bins'].assignee == 'c'

    asyncio.run(run())


def test_two_creates_of_one_completion_take_two_turns():
    async def run():
        twice = made_from('bins', create('bins'), create('bins'))
        world, _ = await real_world(replace(twice, assignee=ROTATION))
        async with started(world):
            await complete_bin(world, assignee='a')

            assert [task.assignee for task in world.state.tasks() if task.is_open] == ['b', 'c']

    asyncio.run(run())


def test_the_members_are_the_current_ones():
    async def run():
        world, _ = await real_world(replace(made_from('bins'), assignee=FixedAssignee('a')))
        world.definitions.household = ()

        await run_action(world, create('bins'), Completion(completed_bin(), NOON))

        assert [task.assignee for task in world.state.tasks()] == [None]

    asyncio.run(run())


@pytest.mark.parametrize(
    ('list_id', 'status'),
    [(CHORES.id, TaskStatus.NEEDS_ACTION), (ERRANDS.id, TaskStatus.COMPLETED)],
    ids=['open', 'finished, in another list'],
)
def test_a_uid_that_is_held_is_done(list_id: str, status: TaskStatus, caplog: pytest.LogCaptureFixture):
    async def run():
        world, store = await real_world(made_from('bins'))
        _ = await world.state.create(Task(list_id, BIN_FIRST, '', 'Held', status=status))
        store.writes.clear()

        await run_action(world, create('bins'), Completion(completed_bin(), NOON))

        assert store.writes == []

    asyncio.run(run())
    assert warnings(caplog) == []


@pytest.mark.parametrize('on_the_server', [True, False], ids=['the server has the UID', 'no list has the UID'])
def test_a_refused_create_ends_the_step_with_a_warning(on_the_server: bool, caplog: pytest.LogCaptureFixture):
    async def run():
        world, store = await real_world(made_from('other'), made_from('bins', create('bins'), create('other')))
        async with started(world):
            _ = await world.add('bin', 'bins')
            if on_the_server:
                _ = store.put(Task(CHORES.id, BIN_FIRST, '', 'From before', prev_uid='bin', template_id='bins'))
            else:
                # what the store raises when the server answers 404
                store.refusals['bins'] = Conflict('refused')
            _ = await world.complete('bin')
            await world.settle()

            assert list(follow_ups(world)) == ['other']
            await world.sync()
            assert world.checkpoint.saves == [SAVED]

    asyncio.run(run())
    (warning,) = warnings(caplog)
    assert BIN_FIRST in warning
    assert repr(CHORES.id) in warning


@pytest.mark.parametrize('answer_lost', [False, True], ids=['nothing stored', 'the answer lost'])
def test_a_create_that_fails_is_made_once(answer_lost: bool):
    async def run():
        world, store = await real_world(made_from('bins', create('bins')))
        async with started(world):
            _ = await world.add('bin', 'bins')
            if answer_lost:
                store.lost = {'bins'}
            else:
                store.refusals['bins'] = StoreError('down')
            _ = await world.complete('bin')
            await world.settle()
            store.refusals.clear()
            store.creates.clear()

            await world.sync()
            await world.sync()

            assert store.creates.count('bins') == (0 if answer_lost else 1)
            assert list(follow_ups(world)) == ['bins']

    asyncio.run(run())


def test_a_retry_uses_the_template_as_it_then_is():
    async def run():
        world, store = await real_world(made_from('other'), made_from('bins', create('other')))
        async with started(world):
            store.refusals['other'] = StoreError('down')
            await complete_bin(world)
            world.definitions.add(replace(made_from('other'), summary='Renamed'))
            store.refusals.clear()

            await world.sync()

            assert follow_ups(world)['other'].summary == 'Renamed'

    asyncio.run(run())


@pytest.mark.parametrize('by_the_retry', [False, True], ids=['on the first try', 'by the retry'])
def test_a_template_that_is_gone_creates_nothing(by_the_retry: bool, caplog: pytest.LogCaptureFixture):
    async def run():
        world, store = await real_world(made_from('bins', create('other'), create('bins')))
        async with started(world):
            if by_the_retry:
                world.definitions.add(made_from('other'))
                store.refusals['other'] = StoreError('down')
            await complete_bin(world)
            _ = world.definitions.templates.pop('other', None)
            store.refusals.clear()

            await world.sync()

            assert list(follow_ups(world)) == ['bins']
            assert world.checkpoint.saves == [SAVED]

    asyncio.run(run())
    dropped = [message for message in warnings(caplog) if message.startswith('dropped')]
    assert len(dropped) == 1


@pytest.mark.parametrize(
    ('impossible', 'refusal'),
    [
        pytest.param(create('other', list_id='gone'), None, id='a list that is gone'),
        pytest.param(create('other'), UnwritableTask('a control character in summary'), id='unwritable'),
        pytest.param(create('other', due=OffsetDue(CalendarDuration(days=3_000_000))), None, id='due past 9999'),
    ],
)
def test_a_create_that_cannot_work_is_dropped(
    impossible: CreateAction, refusal: Exception | None, caplog: pytest.LogCaptureFixture
):
    async def run():
        world, store = await real_world(made_from('other'), made_from('bins', impossible, create('bins')))
        if refusal is not None:
            store.refusals['other'] = refusal
        async with started(world):
            await complete_bin(world)
            await world.sync()

            assert list(follow_ups(world)) == ['bins']
            assert world.checkpoint.saves == [SAVED]

    asyncio.run(run())
    assert len(warnings(caplog)) == 1
    assert [record.exc_info for record in caplog.records if record.exc_info] == []


def test_a_restart_between_two_creates_leaves_one_instance_of_each():
    async def run():
        world, store = await real_world(
            made_from('other'), made_from('bins', create('bins'), create('other')), checkpoint=EARLIER
        )
        async with started(world):
            store.stuck = {'other'}
            _ = await world.add('bin', 'bins')
            _ = await world.complete('bin')
            async with asyncio.timeout(LIMIT):
                _ = await store.reached.wait()
            assert list(follow_ups(world)) == ['bins']

        store.stuck = set()
        world.actions = RealActions(world)
        world.now = A_DAY_LATER
        async with started(world):
            await world.settle()

            assert sorted(map(str, follow_ups(world))) == ['bins', 'other']

    asyncio.run(run())


def test_log_lines_name_tasks_by_uid_and_hold_none_of_their_text(caplog: pytest.LogCaptureFixture):
    secrets = ('Secret title', 'Secret note', 'secret-tag', 'secret-member')

    async def run():
        title, note, tag, member = secrets
        secret = replace(
            made_from('other'), summary=title, description=note, categories=(tag,), assignee=FixedAssignee(member)
        )
        assigned = create('other')
        world, store = await real_world(secret, made_from('bins', assigned, assigned, create('gone')))
        world.definitions.household = (Member(member, member),)
        store.refusals['other'] = StoreError('down')
        async with started(world):
            await complete_bin(world, summary=title, description=note, categories=(tag,), assignee=member)
            store.refusals['other'] = Conflict('refused')
            await world.sync()

    caplog.set_level(logging.DEBUG, logger='calcify')
    asyncio.run(run())
    assert BIN_FIRST in caplog.text
    assert [secret for secret in secrets if secret in caplog.text] == []


async def update_bins(world: World, changes: InstanceChanges):
    """Update the open instances of ``bins``, as after the completion of one."""
    await run_action(world, UpdateAction('bins', changes), Completion(completed_bin(), NOON))


@pytest.mark.parametrize(
    ('changes', 'expected'),
    [
        pytest.param(RENAME, {'summary': 'New'}, id='title'),
        pytest.param(InstanceChanges(description='New'), {'description': 'New'}, id='notes'),
        pytest.param(InstanceChanges(description=None), {'description': None}, id='no notes'),
        pytest.param(InstanceChanges(priority=5), {'priority': 5}, id='priority'),
        pytest.param(InstanceChanges(priority=0), {'priority': 0}, id='no priority'),
        pytest.param(InstanceChanges(categories=('inside',)), {'categories': ('inside',)}, id='tags'),
        pytest.param(InstanceChanges(categories=()), {'categories': ()}, id='no tags'),
        pytest.param(InstanceChanges(alarm=Alarm(ONE_DAY)), {'alarm': Alarm(ONE_DAY)}, id='alarm'),
        pytest.param(InstanceChanges(alarm=None), {'alarm': None}, id='no alarm'),
        pytest.param(InstanceChanges(assignee='b'), {'assignee': 'b'}, id='assignee'),
        pytest.param(InstanceChanges(assignee=None), {'assignee': None}, id='nobody'),
    ],
)
def test_an_update_changes_only_the_fields_it_sets(changes: InstanceChanges, expected: dict[str, object]):
    async def run():
        world, _ = await real_world(made_from('bins'))
        before = await world.add(
            'one',
            'bins',
            description='Note',
            priority=1,
            categories=('outside',),
            alarm=ALARM,
            assignee='a',
            due=date(2027, 1, 19),
            start=date(2027, 1, 18),
            prev_uid='before',
        )

        await update_bins(world, changes)

        assert replace(world.held('one'), etag='') == replace(replace(before, etag=''), **expected)

    asyncio.run(run())


@pytest.mark.parametrize('how', ['by calcify', 'by another client', 'first seen completed', 'while stopped'])
def test_completing_a_one_time_instance_runs_no_action(how: str):
    async def run():
        actions = (create('bins'), create('other'), UpdateAction('third', RENAME))
        world, store = await real_world(made_from('other'), made_from('third'), made_from('bins', *actions))
        third = await world.add('third', 'third')
        ordinary = await world.add('ordinary', 'bins')
        once = Task(CHORES.id, 'once', '', 'once', template_id='bins', one_time=True)
        done = replace(once, status=TaskStatus.COMPLETED, completed=NOON)
        if how in ('by calcify', 'by another client'):
            once = await world.state.create(once)
        elif how == 'while stopped':
            _ = await world.state.create(done)

        async with started(world):
            if how == 'by calcify':
                _ = await world.complete('once')
            elif how == 'by another client':
                _ = store.put(replace(once, status=TaskStatus.COMPLETED, completed=NOON))
                await world.state.sync()
            elif how == 'first seen completed':
                _ = store.put(done)
                await world.state.sync()
            await world.settle()

            assert follow_ups(world, 'once') == {}
            assert (world.held('third'), world.held('ordinary')) == (third, ordinary)

            await complete_bin(world)

            assert follow_ups(world).keys() == {'bins', 'other'}
            assert world.held('third').summary == 'New'

    asyncio.run(run())


def test_an_update_reaches_an_open_one_time_instance():
    async def run():
        world, _ = await real_world(made_from('bins'))
        _ = await world.add('once', 'bins', one_time=True)

        await update_bins(world, RENAME)

        assert (world.held('once').summary, world.held('once').one_time) == ('New', True)

    asyncio.run(run())


def test_an_update_reaches_every_open_instance_of_its_template():
    async def run():
        world, _ = await real_world(made_from('other'), made_from('bins', UpdateAction('bins', RENAME)))
        async with started(world):
            _ = await world.add('here', 'bins')
            _ = await world.state.create(Task(ERRANDS.id, 'there', '', 'there', template_id='bins'))
            _ = await world.add('completed', 'bins', status=TaskStatus.COMPLETED)
            _ = await world.add('cancelled', 'bins', status=TaskStatus.CANCELLED)
            _ = await world.add('other', 'other')
            _ = await world.add('one-off', None)

            await complete_bin(world)

            assert {task.uid for task in world.state.tasks() if task.summary == 'New'} == {'here', 'there'}

    asyncio.run(run())


def test_an_update_reaches_what_was_created_before_it():
    async def run():
        actions = (
            create('other', list_id=CHORES.id),
            UpdateAction('other', RENAME),
            create('other', list_id=ERRANDS.id),
        )
        world, _ = await real_world(made_from('other'), made_from('bins', *actions))
        async with started(world):
            await complete_bin(world)

            assert {task.list_id: task.summary for task in world.state.tasks() if task.prev_uid == 'bin'} == {
                CHORES.id: 'New',
                ERRANDS.id: 'other',
            }

    asyncio.run(run())


def test_an_update_leaves_out_the_alarm_of_an_instance_that_is_not_due():
    async def run():
        world, _ = await real_world(made_from('bins'))
        _ = await world.add('due', 'bins', due=date(2027, 1, 19))
        _ = await world.add('not due', 'bins')

        await update_bins(world, InstanceChanges(summary='New', alarm=ALARM))

        assert [(world.held(uid).summary, world.held(uid).alarm) for uid in ('due', 'not due')] == [
            ('New', ALARM),
            ('New', None),
        ]

    asyncio.run(run())


def test_an_instance_that_has_the_values_is_not_written():
    async def run():
        world, store = await real_world(made_from('bins'))
        _ = await world.add('one', 'bins', summary='New')
        store.writes.clear()

        await update_bins(world, RENAME)

        assert store.writes == []

    asyncio.run(run())


def test_an_update_keeps_what_another_client_changed_first():
    async def run():
        world, store = await real_world(made_from('bins'))
        held = await world.add('one', 'bins')
        _ = store.put(replace(held, description='Theirs'))

        await update_bins(world, RENAME)

        assert (world.held('one').summary, world.held('one').description) == ('New', 'Theirs')

    asyncio.run(run())


LEFT_ALONE = [
    pytest.param({'status': TaskStatus.COMPLETED, 'completed': NOON}, id='completed'),
    pytest.param({'status': TaskStatus.CANCELLED}, id='cancelled'),
    pytest.param({'template_id': None}, id='off the template'),
]


@pytest.mark.parametrize('theirs', LEFT_ALONE)
def test_an_instance_that_is_no_longer_open_or_of_the_template_is_not_updated(theirs: dict[str, object]):
    async def run():
        world, store = await real_world(made_from('bins'))
        held = await world.add('one', 'bins')
        writes = await task_actions(world).writes(UpdateAction('bins', RENAME), 0, Completion(completed_bin(), NOON))
        changed = store.put(replace(held, **theirs))

        for write in writes:
            _ = await write.call()

        assert world.held('one') == changed

    asyncio.run(run())


@pytest.mark.parametrize('theirs', LEFT_ALONE)
def test_a_waiting_update_leaves_such_an_instance_though_another_list_holds_its_uid_open(theirs: dict[str, object]):
    async def run():
        world, store = await real_world(made_from('other'), made_from('bins', UpdateAction('other', RENAME)))
        async with started(world):
            _ = await world.add('one', 'other')
            store.down = {'one'}
            await complete_bin(world)
            changed = store.put(replace(world.held('one'), **theirs))
            # an open instance with its UID that was not there when the update was asked for
            other = store.put(Task(ERRANDS.id, 'one', '', 'one', template_id='other'))
            left_alone = [changed, other]
            store.down.clear()
            store.updates.clear()

            await world.sync()

            assert [task for task in world.state.tasks() if task.uid == 'one'] == left_alone
            assert 'one' not in store.updates
            assert world.checkpoint.saves == [SAVED]

    asyncio.run(run())


@pytest.mark.parametrize('theirs', LEFT_ALONE)
def test_a_waiting_update_leaves_such_an_instance_that_moved_to_another_list(theirs: dict[str, object]):
    async def run():
        world, store = await real_world(made_from('other'), made_from('bins', UpdateAction('other', RENAME)))
        async with started(world):
            _ = await world.add('one', 'other')
            store.down = {'one'}
            await complete_bin(world)
            changed = replace(world.held('one'), **theirs)
            store.remove(CHORES.id, 'one')
            changed = store.put(replace(changed, list_id=ERRANDS.id))
            left_alone = [changed]
            store.down.clear()
            store.updates.clear()

            await world.sync()

            assert [task for task in world.state.tasks() if task.uid == 'one'] == left_alone
            assert 'one' not in store.updates
            assert world.checkpoint.saves == [SAVED]

    asyncio.run(run())


async def waiting_rename() -> tuple[World, RefusingStore]:
    """A world where completing ``bins`` renames the open instance ``one`` of ``other``."""
    world, store = await real_world(made_from('other'), made_from('bins', UpdateAction('other', RENAME)))
    _ = await world.add('one', 'other')
    return world, store


@pytest.mark.parametrize('seen', [True, False], ids=['after a failed try', 'unseen by the copy'])
def test_an_update_follows_its_instance_to_another_list(seen: bool, caplog: pytest.LogCaptureFixture):
    async def run():
        world, store = await waiting_rename()
        async with started(world):
            if seen:
                store.down = {'one'}
                await complete_bin(world)
                store.down.clear()
                store.move(world.held('one'), ERRANDS.id)
            else:
                store.move(world.held('one'), ERRANDS.id)
                await complete_bin(world)
                assert [task.summary for task in (await store.load(ERRANDS.id)).tasks] == ['one']

            await world.sync()

            assert [(task.list_id, task.summary) for task in world.state.tasks() if task.uid == 'one'] == [
                (ERRANDS.id, 'New')
            ]
            assert world.checkpoint.saves == [SAVED]

    asyncio.run(run())
    assert [message for message in warnings(caplog) if message.startswith('dropped')] == []


@pytest.mark.parametrize('seen', [True, False], ids=['after a failed try', 'unseen by the copy'])
def test_an_update_of_a_deleted_instance_ends_with_no_write(seen: bool, caplog: pytest.LogCaptureFixture):
    async def run():
        world, store = await waiting_rename()
        async with started(world):
            if seen:
                store.down = {'one'}
                await complete_bin(world)
                store.down.clear()
                store.remove(CHORES.id, 'one')
            else:
                store.remove(CHORES.id, 'one')
                await complete_bin(world)
            store.updates.clear()

            await world.sync()

            assert [task for task in world.state.tasks() if task.uid == 'one'] == []
            assert 'one' not in store.updates
            assert world.checkpoint.saves == [SAVED]

    asyncio.run(run())
    assert [message for message in warnings(caplog) if message.startswith('dropped')] == []


@pytest.mark.parametrize(
    'failing',
    [set[str](), {CHORES.id}, {ERRANDS.id}],
    ids=['both written', 'the first fails', 'the second fails'],
)
def test_an_update_changes_a_uid_that_is_open_in_two_lists_once_each(failing: set[str]):
    async def run():
        world, store = await waiting_rename()
        _ = await world.state.create(Task(ERRANDS.id, 'one', '', 'one', template_id='other'))
        async with started(world):
            store.down_once = {(list_id, 'one') for list_id in failing}
            await complete_bin(world)

            await world.sync()
            await world.sync()

            assert [task.summary for task in world.state.tasks() if task.uid == 'one'] == ['New', 'New']
            assert store.updates.count('one') == 2 + len(failing)

    asyncio.run(run())


def test_only_the_refused_update_is_tried_again():
    async def run():
        world, store = await real_world(made_from('other'), made_from('bins', UpdateAction('other', RENAME)))
        async with started(world):
            _ = await world.add('one', 'other')
            _ = await world.add('two', 'other')
            store.down = {'one'}
            await complete_bin(world)
            store.down.clear()

            await world.sync()
            await world.sync()

            assert [uid for uid in store.updates if uid in ('one', 'two')] == ['one', 'two', 'one']
            assert [world.held(uid).summary for uid in ('one', 'two')] == ['New', 'New']

    asyncio.run(run())


def test_an_update_of_a_template_that_is_gone_writes_nothing(caplog: pytest.LogCaptureFixture):
    async def run():
        world, store = await real_world()
        _ = await world.add('one', 'bins')
        store.writes.clear()

        await update_bins(world, RENAME)

        assert store.writes == []

    asyncio.run(run())
    assert len(warnings(caplog)) == 1


def test_an_assignee_who_is_gone_is_not_assigned():
    async def run():
        world, _ = await real_world(made_from('bins'))
        _ = await world.add('one', 'bins', assignee='a')

        await update_bins(world, InstanceChanges(summary='New', assignee='gone'))

        assert (world.held('one').summary, world.held('one').assignee) == ('New', 'a')

    asyncio.run(run())
