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
    NoSchedule,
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
    apply_edits_to_open_instances=True,
)
RENAMED = replace(BINS, summary='New')


async def bins_world(template: Template = BINS) -> tuple[World, RefusingStore]:
    return await real_world(template)


def rewrites(world: World, before: Template, after: Template) -> Sequence[Write]:
    """Save ``after``, and ask for the writes of the edit."""
    world.definitions.add(after)
    return task_actions(world).rewrites(TemplateUpdated(before, after))


async def call(writes: Sequence[Write]):
    for write in writes:
        _ = await write.call()


async def edit(world: World, before: Template, after: Template):
    await call(rewrites(world, before, after))


async def add_instance(world: World, uid: str = 'one', **fields: object) -> Task:
    """An instance that has the values of ``BINS``, unless ``fields`` says otherwise."""
    values: dict[str, object] = {
        'summary': BINS.summary,
        'description': BINS.description,
        'priority': BINS.priority,
        'categories': BINS.categories,
    }
    return await world.add(uid, 'bins', **values | fields)


@pytest.mark.parametrize(
    'after',
    [
        pytest.param(RENAMED, id='title'),
        pytest.param(replace(BINS, description=None), id='notes'),
        pytest.param(replace(BINS, priority=5), id='priority'),
        pytest.param(replace(BINS, categories=('inside',)), id='tags'),
        pytest.param(replace(BINS, alarm=None), id='alarm'),
    ],
)
def test_an_edit_of_one_copied_field_writes_all_of_them(after: Template):
    async def run():
        world, _ = await bins_world()
        before = await add_instance(
            world,
            summary='Theirs',
            description='Theirs',
            priority=9,
            categories=('theirs',),
            alarm=THEIR_ALARM,
            due=date(2027, 1, 19),
            start=date(2027, 1, 18),
            assignee='a',
            prev_uid='before',
        )

        await edit(world, BINS, after)

        assert replace(world.held('one'), etag='') == replace(
            before,
            etag='',
            summary=after.summary,
            description=after.description,
            priority=after.priority,
            categories=after.categories,
            alarm=after.alarm,
        )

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
        pytest.param(BINS, replace(BINS, on_completed=(UpdateAction('bins', RENAME),)), id='the actions'),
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

        assert rewrites(world, before, after) == ()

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
    """The instance before ``one``, completed at ``DONE`` and in another list."""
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
        pytest.param(predecessor(status=TaskStatus.CANCELLED), id='cancelled'),
        pytest.param(predecessor(completed=None), id='no completion time'),
    ],
)
def test_without_a_completion_the_new_schedule_counts_from_today(before: Task | None):
    async def run():
        assert await due_after_a_schedule_edit(IN_THREE_DAYS, before, at=LATE_EVENING) == date(2027, 1, 5)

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
    ('schedules', 'due', 'alarm', 'expected'),
    [
        pytest.param((NoSchedule(), IN_THREE_DAYS), None, None, (date(2026, 12, 30), ALARM), id='gains a due date'),
        pytest.param((IN_THREE_DAYS, NoSchedule()), OLD_DUE, ALARM, (None, None), id='loses its due date'),
        pytest.param(
            (NoSchedule(), IN_THREE_DAYS), OLD_DUE, THEIR_ALARM, (date(2026, 12, 30), ALARM), id='keeps a due date'
        ),
    ],
)
def test_a_schedule_edit_sets_the_alarm_with_the_due_date(
    schedules: tuple[Schedule, Schedule],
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

        await edit(world, replace(BINS, schedule=old), replace(BINS, schedule=new))

        new_due, new_alarm = expected
        assert replace(world.held('one'), etag='') == replace(before, etag='', due=new_due, alarm=new_alarm)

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


def test_a_try_writes_the_template_as_it_then_is():
    async def run():
        world, _ = await bins_world()
        _ = await add_instance(world)
        writes = rewrites(world, BINS, RENAMED)
        world.definitions.add(replace(RENAMED, summary='Newer', priority=5))

        await call(writes)

        assert (world.held('one').summary, world.held('one').priority) == ('Newer', 5)

    asyncio.run(run())


@pytest.mark.parametrize(
    ('setting', 'theirs'),
    [
        pytest.param(False, {}, id='the setting turned off'),
        pytest.param(True, {'status': TaskStatus.COMPLETED, 'completed': NOON}, id='completed'),
        pytest.param(True, {'status': TaskStatus.CANCELLED}, id='cancelled'),
        pytest.param(True, {'template_id': None}, id='off the template'),
    ],
)
def test_a_try_that_no_longer_applies_writes_nothing(setting: bool, theirs: dict[str, object]):
    async def run():
        world, store = await bins_world()
        held = await add_instance(world)
        writes = rewrites(world, BINS, RENAMED)
        world.definitions.add(replace(RENAMED, apply_edits_to_open_instances=setting))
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
        writes = rewrites(world, BINS, RENAMED)
        del world.definitions.templates['bins']

        with pytest.raises(NotFound):
            await call(writes)

        assert store.updates == []

    asyncio.run(run())


def test_a_try_a_day_later_counts_from_the_later_day():
    async def run():
        world, _ = await bins_world()
        _ = await add_instance(world)
        writes = rewrites(world, BINS, replace(BINS, schedule=IN_THREE_DAYS))
        world.now = A_DAY_LATER

        await call(writes)

        assert world.held('one').due == date(2026, 12, 31)

    asyncio.run(run())


def test_a_write_is_named_by_ids_only():
    async def run():
        world, _ = await bins_world()
        _ = await add_instance(world, assignee='dana')

        (write,) = rewrites(world, BINS, RENAMED)

        assert "'one'" in write.name
        assert "'bins'" in write.name
        assert not any(text in write.name for text in (BINS.summary, 'New', 'Both', 'outside', 'dana', CHORES.name))

    asyncio.run(run())
