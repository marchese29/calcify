"""What an edit of a template writes to its open instances, on a real local copy."""

import asyncio
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from calcify.model.changes import TaskAdded, TaskUpdated, TemplateUpdated
from calcify.model.duration import CalendarDuration
from calcify.model.ports import NotFound
from calcify.model.tasks import Alarm, DueDate, Task, TaskStatus
from calcify.model.templates import (
    AfterCompletionSchedule,
    CalendarSchedule,
    DueRule,
    DueWindow,
    FixedAssignee,
    NoDeadline,
    NoSchedule,
    SameDay,
    Schedule,
    Template,
    UpdateAction,
)
from calcify.reactor import Write
from tests.reactor.helpers import (
    A_DAY_LATER,
    NOON,
    RENAME,
    RefusingStore,
    World,
    made_from,
    real_world,
    task_actions,
)
from tests.state.helpers import CHORES, ERRANDS
from tests.support.account import warnings

ALARM = Alarm(CalendarDuration())
THEIR_ALARM = Alarm(CalendarDuration(seconds=3600))

IN_THREE_DAYS = AfterCompletionSchedule(CalendarDuration(days=3))
TUESDAYS = CalendarSchedule('FREQ=WEEKLY;BYDAY=TU', date(2026, 1, 6))

DONE = datetime(2027, 1, 6, 20, tzinfo=UTC)
"""A Wednesday, a week after ``NOON``."""
OLD_DUE = date(2027, 1, 30)
LATE_EVENING = datetime(2027, 1, 6, 7, tzinfo=UTC)
"""The 6th in UTC, and still the 5th in ``TIMEZONE``."""

BINS = replace(
    made_from('bins'),
    summary='Take out the bins',
    description='Both',
    priority=1,
    categories=('outside',),
    alarm=ALARM,
    due_rule=SameDay(),
    apply_edits_to_open_instances=True,
)
RENAMED = replace(BINS, summary='New')
UNDATED = replace(BINS, due_rule=NoDeadline())
"""``BINS``, whose instances have no due date."""


async def bins_world(template: Template = BINS) -> tuple[World, RefusingStore]:
    return await real_world(template)


async def rewrites(world: World, before: Template, after: Template) -> Sequence[Write]:
    """Save ``after``, and ask for the writes of the edit."""
    world.definitions.add(after)
    return await task_actions(world).rewrites(TemplateUpdated(before, after), waiting=())


async def call(writes: Sequence[Write]):
    for write in writes:
        _ = await write.call()


async def edit(world: World, before: Template, after: Template):
    await call(await rewrites(world, before, after))


async def add_instance(world: World, uid: str = 'one', **fields: object) -> Task:
    """An instance that has the values of ``BINS``, unless ``fields`` says otherwise."""
    values: dict[str, object] = {
        'summary': BINS.summary,
        'description': BINS.description,
        'priority': BINS.priority,
        'categories': BINS.categories,
    }
    return await world.add(uid, 'bins', **values | fields)


async def add_their_instance(world: World, **fields: object) -> Task:
    """An instance that another client changed all of, unless ``fields`` says otherwise."""
    values: dict[str, object] = {
        'summary': 'Theirs',
        'description': 'Theirs',
        'priority': 9,
        'categories': ('theirs',),
        'alarm': THEIR_ALARM,
        'due': date(2027, 1, 19),
        'start': date(2027, 1, 18),
        'assignee': 'a',
        'prev_uid': 'before',
    }
    return await add_instance(world, 'one', **values | fields)


@pytest.mark.parametrize(
    ('after', 'written'),
    [
        pytest.param(RENAMED, {'summary': 'New'}, id='title'),
        pytest.param(replace(BINS, description='Just one'), {'description': 'Just one'}, id='notes'),
        pytest.param(replace(BINS, priority=5), {'priority': 5}, id='priority'),
        pytest.param(replace(BINS, categories=('inside',)), {'categories': ('inside',)}, id='tags'),
        pytest.param(
            replace(BINS, alarm=Alarm(CalendarDuration(seconds=60))),
            {'alarm': Alarm(CalendarDuration(seconds=60))},
            id='alarm',
        ),
        pytest.param(replace(RENAMED, priority=5), {'summary': 'New', 'priority': 5}, id='two fields'),
        pytest.param(replace(BINS, description=None), {'description': None}, id='notes cleared'),
        pytest.param(replace(BINS, categories=()), {'categories': ()}, id='tags cleared'),
        pytest.param(replace(BINS, alarm=None), {'alarm': None}, id='alarm cleared'),
    ],
)
def test_an_edit_writes_only_the_fields_it_changed(after: Template, written: dict[str, object]):
    async def run():
        world, store = await bins_world()
        before = await add_their_instance(world)

        await edit(world, BINS, after)

        assert replace(world.held('one'), etag='') == replace(before, etag='', **written)
        assert store.updates == ['one']

    asyncio.run(run())


def test_an_alarm_edit_gives_an_instance_without_a_due_date_no_alarm():
    async def run():
        world, store = await bins_world()
        _ = await add_instance(world)

        await edit(world, BINS, replace(BINS, alarm=THEIR_ALARM))

        assert world.held('one').alarm is None
        assert store.updates == []

    asyncio.run(run())


def test_an_edit_reaches_an_open_one_time_instance():
    async def run():
        world, _ = await bins_world()
        _ = await add_instance(world, one_time=True)

        await edit(world, BINS, RENAMED)

        assert (world.held('one').summary, world.held('one').one_time) == ('New', True)

    asyncio.run(run())


def test_every_open_instance_of_the_template_is_written_once():
    async def run():
        world, store = await bins_world()
        _ = await add_instance(world, 'here')
        _ = await world.state.create(Task(ERRANDS.id, 'there', '', 'there', template_id='bins'))
        _ = await add_instance(world, 'completed', status=TaskStatus.COMPLETED)
        _ = await add_instance(world, 'cancelled', status=TaskStatus.CANCELLED)
        _ = await world.add('other', 'other')
        _ = await world.add('one-off', None)

        await edit(world, BINS, RENAMED)

        assert sorted(store.updates) == ['here', 'there']
        assert {task.uid for task in world.state.tasks() if task.summary == 'New'} == {'here', 'there'}

    asyncio.run(run())


OFF = replace(BINS, apply_edits_to_open_instances=False)


@pytest.mark.parametrize(
    ('before', 'after'),
    [
        pytest.param(BINS, replace(BINS, list_id=ERRANDS.id), id='the list'),
        pytest.param(BINS, replace(BINS, assignee=FixedAssignee('a')), id='the assignee rule'),
        pytest.param(BINS, replace(BINS, on_completed=(UpdateAction('bins', RENAME),)), id='the actions'),
        pytest.param(BINS, UNDATED, id='the due rule'),
        pytest.param(UNDATED, replace(BINS, due_rule=DueWindow(CalendarDuration(days=7))), id='gaining a deadline'),
        pytest.param(BINS, OFF, id='the setting turned off'),
        pytest.param(OFF, BINS, id='the setting turned on'),
        pytest.param(OFF, replace(OFF, summary='New'), id='the title, with the setting off'),
        pytest.param(BINS, replace(OFF, schedule=IN_THREE_DAYS), id='the schedule, turning the setting off'),
    ],
)
def test_an_edit_that_reaches_no_instance_gives_no_writes(before: Template, after: Template):
    async def run():
        world, _ = await bins_world()
        _ = await add_instance(world, summary='Theirs')

        assert await rewrites(world, before, after) == ()

    asyncio.run(run())


def test_an_edit_that_turns_the_setting_on_and_changes_the_title_writes():
    async def run():
        world, _ = await bins_world()
        _ = await add_instance(world)

        await edit(world, OFF, RENAMED)

        assert world.held('one').summary == 'New'

    asyncio.run(run())


async def due_after_a_schedule_edit(
    schedule: Schedule, predecessor: Task | None, at: datetime = NOON
) -> DueDate | None:
    """The due date a new ``schedule`` gives an instance whose predecessor is ``predecessor``."""
    world, _ = await bins_world()
    world.now = at
    if predecessor is not None:
        _ = await world.state.create(predecessor)
    _ = await add_instance(world, due=OLD_DUE, prev_uid='before')
    await edit(world, BINS, replace(BINS, schedule=schedule))
    return world.held('one').due


def predecessor(**fields: object) -> Task:
    """The instance before ``one``, in another list, and completed at ``DONE`` unless ``fields`` says otherwise."""
    task = Task(ERRANDS.id, 'before', '', 'before', template_id='other', status=TaskStatus.COMPLETED, completed=DONE)
    return replace(task, **fields)


@pytest.mark.parametrize(
    ('schedule', 'expected'),
    [
        pytest.param(IN_THREE_DAYS, date(2027, 1, 9), id='after completion'),
        pytest.param(TUESDAYS, date(2027, 1, 12), id='calendar'),
    ],
)
def test_a_new_schedule_counts_from_a_completed_predecessor(schedule: Schedule, expected: date):
    async def run():
        assert await due_after_a_schedule_edit(schedule, predecessor()) == expected

    asyncio.run(run())


@pytest.mark.parametrize(
    ('template_id', 'expected'),
    [('bins', date(2027, 1, 19)), ('other', date(2027, 1, 12))],
    ids=['its own template', 'another template'],
)
def test_a_calendar_schedule_skips_the_predecessors_due_day_of_its_own_template(template_id: str, expected: date):
    async def run():
        before = predecessor(template_id=template_id, due=date(2027, 1, 12))

        assert await due_after_a_schedule_edit(TUESDAYS, before) == expected

    asyncio.run(run())


@pytest.mark.parametrize(
    'before',
    [
        pytest.param(None, id='not held'),
        pytest.param(predecessor(status=TaskStatus.NEEDS_ACTION), id='open again'),
        pytest.param(predecessor(completed=None), id='no completion time'),
    ],
)
def test_without_a_completion_the_new_schedule_counts_from_today(before: Task | None):
    async def run():
        assert await due_after_a_schedule_edit(IN_THREE_DAYS, before, at=LATE_EVENING) == date(2027, 1, 5)

    asyncio.run(run())


def skipped(**fields: object) -> Task:
    """The instance before ``one``, cancelled and in another list."""
    values: dict[str, object] = {'status': TaskStatus.CANCELLED, 'completed': None}
    return predecessor(**values | fields)


TUESDAYS_AND_FRIDAYS = CalendarSchedule('FREQ=WEEKLY;BYDAY=TU,FR', date(2026, 1, 6))


@pytest.mark.parametrize(
    ('template_id', 'edited', 'expected'),
    [
        pytest.param('bins', date(2035, 1, 1), date(2035, 1, 5), id='before the skipped day'),
        pytest.param('bins', date(2035, 1, 10), date(2035, 1, 12), id='after the skipped day'),
        pytest.param('other', date(2035, 1, 1), date(2035, 1, 2), id='another template'),
    ],
)
def test_a_calendar_schedule_counts_from_a_skipped_predecessor(template_id: str, edited: date, expected: date):
    async def run():
        before = skipped(template_id=template_id, due=date(2035, 1, 2))
        at = datetime(edited.year, edited.month, edited.day, 12, tzinfo=UTC)

        assert await due_after_a_schedule_edit(TUESDAYS_AND_FRIDAYS, before, at=at) == expected

    asyncio.run(run())


@pytest.mark.parametrize('skipped_due', [None, date(2027, 2, 19)], ids=['no due date', 'due after the edit'])
def test_an_after_completion_schedule_counts_from_the_edit_after_a_skip(skipped_due: date | None):
    async def run():
        before = skipped(template_id='bins', due=skipped_due)

        assert await due_after_a_schedule_edit(IN_THREE_DAYS, before, at=LATE_EVENING) == date(2027, 1, 8)

    asyncio.run(run())


async def add_instance_after_a_skip(world: World, alarm: Alarm | None = None) -> Task:
    _ = await world.state.create(skipped(template_id='bins'))
    return await add_instance(world, due=OLD_DUE, prev_uid='before', alarm=alarm)


def test_a_schedule_without_a_due_date_takes_it_from_an_instance_after_a_skip():
    async def run():
        world, _ = await bins_world()
        _ = await add_instance_after_a_skip(world, alarm=ALARM)

        await edit(world, replace(BINS, schedule=IN_THREE_DAYS), replace(UNDATED, schedule=NoSchedule()))

        assert (world.held('one').due, world.held('one').alarm) == (None, None)

    asyncio.run(run())


def test_an_edit_that_leaves_the_schedule_does_not_move_a_due_date_after_a_skip():
    async def run():
        world, _ = await bins_world()
        _ = await add_instance_after_a_skip(world)

        await edit(world, replace(BINS, schedule=TUESDAYS), replace(RENAMED, schedule=TUESDAYS))

        assert (world.held('one').summary, world.held('one').due) == ('New', OLD_DUE)

    asyncio.run(run())


def test_a_try_a_day_later_counts_from_the_day_of_the_edit_after_a_skip():
    async def run():
        world, _ = await bins_world()
        _ = await add_instance_after_a_skip(world)
        writes = await rewrites(world, BINS, replace(BINS, schedule=IN_THREE_DAYS))
        world.now = A_DAY_LATER

        await call(writes)

        assert world.held('one').due == date(2027, 1, 2)

    asyncio.run(run())


def test_an_instance_with_no_predecessor_is_due_from_today():
    async def run():
        world, _ = await bins_world()
        world.now = LATE_EVENING
        _ = await add_instance(world, due=OLD_DUE)

        await edit(world, BINS, replace(BINS, schedule=IN_THREE_DAYS))

        assert world.held('one').due == date(2027, 1, 5)

    asyncio.run(run())


@pytest.mark.parametrize(
    ('schedules', 'rule', 'due', 'alarm', 'expected'),
    [
        pytest.param(
            (NoSchedule(), IN_THREE_DAYS), SameDay(), None, None, (date(2026, 12, 30), ALARM), id='gains a due date'
        ),
        pytest.param(
            (IN_THREE_DAYS, NoSchedule()), NoDeadline(), OLD_DUE, THEIR_ALARM, (None, None), id='loses its due date'
        ),
        pytest.param(
            (IN_THREE_DAYS, NoSchedule()),
            DueWindow(CalendarDuration(days=7)),
            OLD_DUE,
            THEIR_ALARM,
            (date(2027, 1, 6), THEIR_ALARM),
            id='moves a due date',
        ),
        pytest.param(
            (NoSchedule(), IN_THREE_DAYS),
            SameDay(),
            date(2026, 12, 30),
            THEIR_ALARM,
            (date(2026, 12, 30), THEIR_ALARM),
            id='leaves a due date',
        ),
        pytest.param((NoSchedule(), IN_THREE_DAYS), NoDeadline(), None, None, (None, None), id='stays undated'),
    ],
)
def test_a_schedule_edit_sets_the_alarm_with_the_due_date(
    schedules: tuple[Schedule, Schedule],
    rule: DueRule,
    due: DueDate | None,
    alarm: Alarm | None,
    expected: tuple[DueDate | None, Alarm | None],
):
    async def run():
        world, _ = await bins_world()
        before = await add_instance(
            world, summary='Theirs', description=None, priority=9, categories=(), due=due, alarm=alarm
        )
        old, new = schedules

        await edit(world, replace(BINS, schedule=old, due_rule=rule), replace(BINS, schedule=new, due_rule=rule))

        new_due, new_alarm = expected
        assert replace(world.held('one'), etag='') == replace(before, etag='', due=new_due, alarm=new_alarm)

    asyncio.run(run())


@pytest.mark.parametrize(
    ('alarm', 'due', 'written'),
    [
        pytest.param(THEIR_ALARM, OLD_DUE, THEIR_ALARM, id='moves a due date'),
        pytest.param(None, None, None, id='clears it'),
    ],
)
def test_an_edit_of_the_alarm_and_the_schedule_gives_the_templates_alarm(
    alarm: Alarm | None, due: DueDate | None, written: Alarm | None
):
    async def run():
        world, _ = await bins_world()
        _ = await add_instance(world, due=due, alarm=ALARM if due else None)
        after = replace(BINS, schedule=IN_THREE_DAYS, alarm=alarm, due_rule=SameDay())

        await edit(world, BINS, after)

        assert (world.held('one').due, world.held('one').alarm) == (date(2026, 12, 30), written)

    asyncio.run(run())


def test_a_title_edit_gives_an_instance_without_a_due_date_no_alarm():
    async def run():
        world, _ = await bins_world()
        _ = await add_instance(world)

        await edit(world, BINS, RENAMED)

        assert (world.held('one').summary, world.held('one').alarm) == ('New', None)

    asyncio.run(run())


def test_an_edit_of_the_title_and_the_schedule_is_one_write():
    async def run():
        world, store = await bins_world()
        _ = await add_instance(world)

        async with world.state.subscribe() as subscription:
            await edit(world, BINS, replace(RENAMED, schedule=IN_THREE_DAYS))
            _ = await world.add('end', None)
            updates: list[TaskUpdated] = []
            async for change in subscription.changes:
                if isinstance(change, TaskAdded):
                    break
                assert isinstance(change, TaskUpdated)
                updates.append(change)

        assert store.updates == ['one']
        assert [(update.after.summary, update.after.due) for update in updates] == [('New', date(2026, 12, 30))]

    asyncio.run(run())


def test_an_instance_that_has_the_values_is_not_written():
    async def run():
        world, store = await bins_world()
        _ = await add_instance(world, summary='New')

        await edit(world, BINS, RENAMED)

        assert store.updates == []

    asyncio.run(run())


@pytest.mark.parametrize(
    ('after', 'theirs'),
    [
        pytest.param(RENAMED, {'due': OLD_DUE, 'start': date(2027, 1, 18), 'assignee': 'b'}, id='a title edit'),
        pytest.param(
            replace(BINS, schedule=IN_THREE_DAYS),
            {'summary': 'Theirs', 'description': 'Theirs', 'priority': 9, 'categories': ('theirs',)},
            id='a schedule edit',
        ),
        pytest.param(
            RENAMED,
            {'description': 'Theirs', 'priority': 9, 'categories': ('theirs',)},
            id='a title edit, to the other fields',
        ),
    ],
)
@pytest.mark.parametrize('seen', [True, False], ids=['seen', 'refused first'])
def test_another_clients_change_to_what_is_not_rewritten_survives(
    after: Template, theirs: dict[str, object], seen: bool
):
    async def run():
        world, store = await bins_world()
        held = await add_instance(world)
        _ = store.put(replace(held, **theirs))
        if seen:
            await world.state.sync()

        await edit(world, BINS, after)

        written = world.held('one')
        assert replace(written, **theirs) == written
        assert (written.summary, written.due) != (held.summary, held.due)
        assert len(store.updates) == (1 if seen else 2)

    asyncio.run(run())


def test_a_try_writes_the_edits_fields_as_the_template_then_has_them():
    async def run():
        world, _ = await bins_world()
        _ = await add_instance(world)
        writes = await rewrites(world, BINS, RENAMED)
        world.definitions.add(replace(RENAMED, summary='Newer', priority=5))

        await call(writes)

        assert (world.held('one').summary, world.held('one').priority) == ('Newer', BINS.priority)

    asyncio.run(run())


@pytest.mark.parametrize(
    'theirs',
    [
        pytest.param({'status': TaskStatus.COMPLETED, 'completed': NOON}, id='completed'),
        pytest.param({'status': TaskStatus.CANCELLED}, id='cancelled'),
        pytest.param({'template_id': None}, id='off the template'),
    ],
)
def test_a_try_that_no_longer_applies_writes_nothing(theirs: dict[str, object]):
    async def run():
        world, store = await bins_world()
        held = await add_instance(world)
        writes = await rewrites(world, BINS, RENAMED)
        changed = store.put(replace(held, **theirs))
        await world.state.sync()

        await call(writes)

        assert store.updates == []
        assert world.held('one') == changed

    asyncio.run(run())


def test_a_try_after_the_template_was_deleted_raises_not_found():
    async def run():
        world, store = await bins_world()
        _ = await add_instance(world)
        writes = await rewrites(world, BINS, RENAMED)
        del world.definitions.templates['bins']

        with pytest.raises(NotFound):
            await call(writes)

        assert store.updates == []

    asyncio.run(run())


def test_a_try_a_day_later_counts_from_the_day_of_the_edit():
    async def run():
        world, _ = await bins_world()
        _ = await add_instance(world)
        writes = await rewrites(world, BINS, replace(BINS, schedule=IN_THREE_DAYS))
        world.now = A_DAY_LATER

        await call(writes)

        assert world.held('one').due == date(2026, 12, 30)

    asyncio.run(run())


FOURTH_SATURDAY = CalendarSchedule('FREQ=WEEKLY;INTERVAL=4;BYDAY=SA', None)
WITHOUT_A_FIRST_DATE = replace(BINS, schedule=FOURTH_SATURDAY)


def dated(starts: date) -> Template:
    return replace(BINS, schedule=replace(FOURTH_SATURDAY, starts=starts))


@pytest.mark.parametrize(
    ('added', 'starts', 'follower_due', 'by_hand_due'),
    [
        pytest.param(
            ('follower', 'by-hand'), date(2027, 1, 9), date(2027, 1, 9), date(2027, 1, 9), id='follower first'
        ),
        pytest.param(
            ('by-hand', 'follower'), date(2027, 1, 2), date(2027, 1, 30), date(2027, 1, 2), id='by hand first'
        ),
    ],
)
def test_a_schedule_edit_without_a_first_date_sets_one_for_all(
    added: tuple[str, str], starts: date, follower_due: date, by_hand_due: date
):
    async def run():
        world, _ = await bins_world()
        _ = await world.state.create(predecessor())
        for uid in added:
            _ = await add_instance(world, uid, prev_uid='before' if uid == 'follower' else None)

        await edit(world, BINS, WITHOUT_A_FIRST_DATE)

        assert world.definitions.started == [dated(starts)]
        assert (world.held('follower').due, world.held('by-hand').due) == (follower_due, by_hand_due)

    asyncio.run(run())


def test_a_one_time_instance_sets_no_first_date():
    async def run():
        world, _ = await bins_world()
        world.now = datetime(2035, 1, 2, 12, tzinfo=UTC)
        _ = await add_instance(world, one_time=True)

        await edit(world, BINS, WITHOUT_A_FIRST_DATE)

        assert world.held('one').due == date(2035, 1, 6)
        assert world.definitions.started == []
        assert world.definitions.templates['bins'] == WITHOUT_A_FIRST_DATE

    asyncio.run(run())


@pytest.mark.parametrize(
    'added', [('ordinary', 'once'), ('once', 'ordinary')], ids=['ordinary first', 'one-time first']
)
def test_an_ordinary_instance_sets_the_first_date_before_a_one_time_one_is_written(added: tuple[str, str]):
    async def run():
        world, _ = await bins_world()
        world.now = datetime(2035, 1, 2, 12, tzinfo=UTC)
        completed = datetime(2034, 12, 20, 20, tzinfo=UTC)
        _ = await world.state.create(predecessor(template_id='bins', due=date(2034, 12, 20), completed=completed))
        for uid in added:
            prev_uid = 'before' if uid == 'ordinary' else None
            _ = await add_instance(world, uid, prev_uid=prev_uid, one_time=uid == 'once')

        await edit(world, BINS, WITHOUT_A_FIRST_DATE)

        assert world.definitions.started == [dated(date(2034, 12, 23))]
        assert (world.held('ordinary').due, world.held('once').due) == (date(2034, 12, 23), date(2035, 1, 20))

    asyncio.run(run())


def test_a_one_time_instance_that_names_a_predecessor_sets_no_first_date():
    async def run():
        world, _ = await bins_world()
        _ = await world.state.create(predecessor())
        _ = await add_instance(world, one_time=True, prev_uid='before')

        await edit(world, BINS, WITHOUT_A_FIRST_DATE)

        assert world.held('one').due == date(2027, 1, 9)
        assert world.definitions.started == []

    asyncio.run(run())


def test_the_first_date_is_saved_once_before_any_write():
    async def run():
        world, store = await bins_world()
        _ = await add_instance(world, 'here')
        _ = await add_instance(world, 'there')

        writes = await rewrites(world, BINS, WITHOUT_A_FIRST_DATE)

        assert world.definitions.started == [dated(date(2027, 1, 2))]
        assert store.updates == []

        world.now = datetime(2027, 3, 1, 12, tzinfo=UTC)
        await call(writes)

        assert world.definitions.started == [dated(date(2027, 1, 2))]
        assert (world.held('here').due, world.held('there').due) == (date(2027, 1, 2), date(2027, 1, 2))

    asyncio.run(run())


def test_a_first_date_saved_since_the_edit_is_the_one_counted_from():
    async def run():
        world, _ = await bins_world()
        _ = await add_instance(world)
        world.definitions.add(dated(date(2027, 1, 16)))

        writes = await task_actions(world).rewrites(TemplateUpdated(BINS, WITHOUT_A_FIRST_DATE), waiting=())
        await call(writes)

        assert world.definitions.started == []
        assert world.held('one').due == date(2027, 1, 16)

    asyncio.run(run())


def test_no_first_date_is_saved_for_a_schedule_since_replaced():
    async def run():
        world, _ = await bins_world()
        _ = await add_instance(world)
        later = replace(BINS, schedule=TUESDAYS)
        world.definitions.add(later)

        writes = await task_actions(world).rewrites(TemplateUpdated(BINS, WITHOUT_A_FIRST_DATE), waiting=())
        await call(writes)

        assert world.definitions.templates['bins'] == later
        assert world.definitions.started == []
        assert world.held('one').due == date(2027, 1, 2)

    asyncio.run(run())


def test_an_edit_of_a_template_deleted_as_it_saves_the_date_writes_nothing():
    async def run():
        world, store = await bins_world()
        _ = await add_instance(world)
        world.definitions.before_first_date = lambda: world.definitions.templates.clear()

        assert await rewrites(world, BINS, WITHOUT_A_FIRST_DATE) == ()
        assert store.updates == []

    asyncio.run(run())


@pytest.mark.parametrize(
    ('schedule', 'expected'),
    [
        pytest.param(IN_THREE_DAYS, date(2026, 12, 30), id='past the year 9999'),
        pytest.param(FOURTH_SATURDAY, date(2027, 1, 2), id='no first date to give'),
    ],
)
def test_a_date_that_cannot_be_worked_out_does_not_stop_the_other_instances(
    schedule: Schedule, expected: date, caplog: pytest.LogCaptureFixture
):
    async def run():
        world, _ = await bins_world()
        _ = await world.state.create(predecessor(completed=datetime(9999, 12, 31, 20, tzinfo=UTC)))
        # the first in the copy, so the first asked for a first date
        _ = await add_instance(world, 'stuck', due=OLD_DUE, prev_uid='before')
        _ = await add_instance(world, 'other', due=OLD_DUE)

        await edit(world, BINS, replace(RENAMED, schedule=schedule))

        stuck, other = world.held('stuck'), world.held('other')
        assert (stuck.summary, stuck.due) == ('New', OLD_DUE)
        assert (other.summary, other.due) == ('New', expected)

    asyncio.run(run())
    assert warnings(caplog) == ["no new due date can be worked out for task 'stuck' of template 'bins'"]


def test_a_write_is_named_by_ids_only():
    async def run():
        world, _ = await bins_world()
        _ = await add_instance(world, assignee='dana')

        (write,) = await rewrites(world, BINS, RENAMED)

        assert "'one'" in write.name
        assert "'bins'" in write.name
        assert not any(text in write.name for text in (BINS.summary, 'New', 'Both', 'outside', 'dana', CHORES.name))

    asyncio.run(run())
