"""What an edit of a template writes to its open instances, on a real local copy."""

import asyncio
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from calcify.model.assignment import assignee_in_turn
from calcify.model.changes import TaskAdded, TaskUpdated, TemplateUpdated
from calcify.model.duration import CalendarDuration
from calcify.model.ports import NotFound
from calcify.model.tasks import Alarm, DueDate, Task, TaskStatus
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
    UpdateAction,
)
from calcify.reactor import Write
from tests.reactor.helpers import (
    A_DAY_LATER,
    HOUSEHOLD,
    NOON,
    RENAME,
    RefusingStore,
    World,
    made_from,
    real_world,
    task_actions,
)
from tests.state.helpers import CHORES, ERRANDS
from tests.support.account import TIMEZONE, warnings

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
    return await task_actions(world).rewrites(TemplateUpdated(before, after, world.now), waiting=())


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
    ('template_id', 'skipped_on', 'expected'),
    [
        pytest.param('bins', date(2035, 1, 1), date(2035, 1, 5), id='before the skipped day'),
        pytest.param('bins', date(2035, 1, 10), date(2035, 1, 12), id='after the skipped day'),
        pytest.param('other', date(2035, 1, 1), date(2035, 1, 2), id='another template'),
    ],
)
def test_a_calendar_schedule_counts_from_a_skipped_predecessor(template_id: str, skipped_on: date, expected: date):
    async def run():
        at = datetime(skipped_on.year, skipped_on.month, skipped_on.day, 12, tzinfo=UTC)
        before = skipped(template_id=template_id, due=date(2035, 1, 2), modified=at)

        # the edit is much later, and does not count
        edited = datetime(2035, 3, 1, 12, tzinfo=UTC)
        assert await due_after_a_schedule_edit(TUESDAYS_AND_FRIDAYS, before, at=edited) == expected

    asyncio.run(run())


@pytest.mark.parametrize('skipped_due', [None, date(2027, 2, 19)], ids=['no due date', 'due after the skip'])
def test_an_after_completion_schedule_counts_from_the_skip(skipped_due: date | None):
    async def run():
        before = skipped(template_id='bins', due=skipped_due, modified=DONE)

        assert await due_after_a_schedule_edit(IN_THREE_DAYS, before, at=A_DAY_LATER) == date(2027, 1, 9)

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


async def add_made_instance(world: World, store: RefusingStore, created: datetime, uid: str = 'one', **fields: object):
    """As ``add_instance``, for one with a ``CREATED``, which only another client can give it here."""
    _ = store.put(replace(await add_instance(world, uid, **fields), created=created))
    await world.state.sync()


@pytest.mark.parametrize(
    'edits',
    [
        pytest.param((DueWindow(CalendarDuration(days=7)),), id='from its due date'),
        pytest.param((NoDeadline(), DueWindow(CalendarDuration(days=7))), id='from a write that waits'),
    ],
)
def test_a_due_rule_edit_that_keeps_every_schedule_date_sets_no_first_date(edits: tuple[DueRule, ...]):
    async def run():
        world, store = await bins_world(WITHOUT_A_FIRST_DATE)
        world.now = in_2035(3)
        await add_made_instance(world, store, in_2035(2), due=date(2035, 1, 6))
        actions = task_actions(world)

        before, writes = WITHOUT_A_FIRST_DATE, ()
        for rule in edits:
            after = replace(before, due_rule=rule)
            world.definitions.add(after)
            waiting = [write.rewrite for write in writes if write.rewrite is not None]
            writes = await actions.rewrites(TemplateUpdated(before, after, world.now), waiting=waiting)
            before = after
        await call(writes)

        assert world.held('one').due == date(2035, 1, 13)
        assert world.definitions.started == []
        assert world.definitions.templates['bins'].schedule == FOURTH_SATURDAY

    asyncio.run(run())


@pytest.mark.parametrize('added', [('older', 'newer'), ('newer', 'older')], ids=['the older first', 'the newer first'])
@pytest.mark.parametrize(
    'before',
    [
        pytest.param(BINS, id='a schedule edit'),
        pytest.param(replace(WITHOUT_A_FIRST_DATE, due_rule=NoDeadline()), id='a due rule edit'),
    ],
)
def test_the_oldest_open_instance_sets_the_first_date_for_all(before: Template, added: tuple[str, str]):
    created = {'older': datetime(2035, 1, 2, 20, tzinfo=UTC), 'newer': datetime(2035, 1, 15, 20, tzinfo=UTC)}

    async def run():
        world, store = await bins_world()
        world.now = datetime(2035, 1, 20, 12, tzinfo=UTC)
        for uid in added:
            await add_made_instance(world, store, created[uid], uid)

        await edit(world, before, WITHOUT_A_FIRST_DATE)

        assert world.definitions.started == [dated(date(2035, 1, 6))]
        assert (world.held('older').due, world.held('newer').due) == (date(2035, 1, 6), date(2035, 2, 3))

    asyncio.run(run())


@pytest.mark.parametrize(
    'added', [('follower', 'by-hand'), ('by-hand', 'follower')], ids=['follower first', 'by hand first']
)
def test_a_schedule_edit_without_a_first_date_sets_one_for_all(added: tuple[str, str]):
    async def run():
        world, _ = await bins_world()
        _ = await world.state.create(predecessor())
        for uid in added:
            _ = await add_instance(world, uid, prev_uid='before' if uid == 'follower' else None)

        await edit(world, BINS, WITHOUT_A_FIRST_DATE)

        # of two made at no known time, the greatest UID is the newest
        assert world.definitions.started == [dated(date(2027, 1, 2))]
        assert (world.held('follower').due, world.held('by-hand').due) == (date(2027, 1, 30), date(2027, 1, 2))

    asyncio.run(run())


def test_a_one_time_instance_sets_no_first_date():
    async def run():
        world, _ = await bins_world()
        _ = await add_instance(world, one_time=True)

        await edit(world, BINS, WITHOUT_A_FIRST_DATE)

        assert world.held('one').due is None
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
        assert (world.held('ordinary').due, world.held('once').due) == (date(2034, 12, 23), None)

    asyncio.run(run())


def test_a_one_time_instance_that_names_a_predecessor_sets_no_first_date():
    async def run():
        world, _ = await bins_world()
        _ = await world.state.create(predecessor())
        _ = await add_instance(world, one_time=True, prev_uid='before')

        await edit(world, BINS, WITHOUT_A_FIRST_DATE)

        assert world.held('one').due is None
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

        edited = TemplateUpdated(BINS, WITHOUT_A_FIRST_DATE, world.now)
        writes = await task_actions(world).rewrites(edited, waiting=())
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

        edited = TemplateUpdated(BINS, WITHOUT_A_FIRST_DATE, world.now)
        writes = await task_actions(world).rewrites(edited, waiting=())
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
        # the older of the two, so the first asked for a first date
        _ = await add_instance(world, 'other', due=OLD_DUE)
        _ = await add_instance(world, 'stuck', due=OLD_DUE, prev_uid='before')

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


def monthly(day: int, starts: date = date(2035, 1, 1)) -> CalendarSchedule:
    return CalendarSchedule(f'FREQ=MONTHLY;BYMONTHDAY={day}', starts)


TENTH = replace(BINS, schedule=monthly(10))
"""``BINS``, on the 10th of each month."""


def windowed(days: int, template: Template = TENTH) -> Template:
    return replace(template, due_rule=DueWindow(CalendarDuration(days=days)))


UNDATED_TENTH = replace(TENTH, due_rule=NoDeadline())


def in_2035(day: int, month: int = 1) -> datetime:
    """Noon of that day for the household."""
    return datetime(2035, month, day, 20, tzinfo=UTC)


FIRST_DONE = predecessor(template_id='bins', due=date(2035, 1, 10), completed=in_2035(8))
"""The instance for 10 January, done two days early."""


async def due_after(
    before: Template,
    after: Template,
    *,
    edited: datetime,
    made: datetime | None = None,
    previous: Task | None = None,
    **fields: object,
) -> DueDate | None:
    """The due date that the edit of ``before`` to ``after`` leaves the instance ``one`` with."""
    world, store = await bins_world(before)
    world.now = edited
    if previous is not None:
        _ = await world.state.create(previous)
        fields = {'prev_uid': 'before'} | fields
    if made is None:
        _ = await add_instance(world, 'one', **fields)
    else:
        await add_made_instance(world, store, made, 'one', **fields)
    await edit(world, before, after)
    return world.held('one').due


@pytest.mark.parametrize(
    ('after', 'previous', 'made', 'due', 'expected'),
    [
        pytest.param(windowed(7), FIRST_DONE, None, date(2035, 2, 10), date(2035, 2, 17), id='a window'),
        pytest.param(windowed(7), None, in_2035(2), date(2035, 1, 10), date(2035, 1, 17), id='a window, after a start'),
        pytest.param(
            windowed(7, replace(TENTH, schedule=monthly(9))),
            FIRST_DONE,
            None,
            date(2035, 2, 10),
            date(2035, 2, 16),
            id='a window and a schedule',
        ),
    ],
)
def test_an_edit_of_the_window_moves_the_due_date(
    after: Template, previous: Task | None, made: datetime | None, due: date, expected: date
):
    async def run():
        held = await due_after(TENTH, after, edited=in_2035(12), made=made, previous=previous, due=due)

        assert held == expected

    asyncio.run(run())


@pytest.mark.parametrize(
    ('previous', 'made'),
    [
        pytest.param(None, in_2035(2), id='after a start'),
        pytest.param(replace(FIRST_DONE, due=None), None, id='after a completion'),
    ],
)
def test_a_chore_that_gains_a_deadline_is_worked_out_afresh(previous: Task | None, made: datetime | None):
    async def run():
        held = await due_after(UNDATED_TENTH, TENTH, edited=in_2035(12), made=made, previous=previous)

        assert held == date(2035, 1, 10)

    asyncio.run(run())


@pytest.mark.parametrize(
    ('made', 'edited', 'expected'),
    [
        pytest.param(in_2035(2), in_2035(3), date(2035, 1, 20), id='edited before the 10th'),
        pytest.param(in_2035(2), in_2035(12), date(2035, 1, 20), id='edited after the 10th'),
        pytest.param(None, in_2035(22), date(2035, 2, 20), id='made at no known time'),
        # the 21st in UTC, and still the 20th for the household
        pytest.param(datetime(2035, 1, 21, 4, tzinfo=UTC), in_2035(1, 2), date(2035, 1, 20), id="the household's day"),
    ],
)
def test_a_moved_chore_counts_from_the_day_the_instance_was_made(
    made: datetime | None, edited: datetime, expected: date
):
    async def run():
        after = replace(TENTH, schedule=monthly(20))

        assert await due_after(TENTH, after, edited=edited, made=made, due=date(2035, 1, 10)) == expected

    asyncio.run(run())


def skipped_on_the_22nd() -> Task:
    return skipped(template_id='bins', due=date(2035, 1, 10), modified=in_2035(22))


@pytest.mark.parametrize(
    ('previous', 'expected'),
    [
        pytest.param(skipped_on_the_22nd(), date(2035, 2, 20), id='skipped'),
        pytest.param(replace(FIRST_DONE, due=date(2035, 2, 10)), date(2035, 2, 20), id='due later'),
        pytest.param(
            replace(FIRST_DONE, due=date(2035, 2, 20), template_id='other'),
            date(2035, 1, 20),
            id='of another template',
        ),
        pytest.param(
            replace(FIRST_DONE, status=TaskStatus.NEEDS_ACTION, completed=None, template_id='other'),
            date(2035, 1, 20),
            id='open again',
        ),
        pytest.param(replace(FIRST_DONE, uid='gone'), date(2035, 1, 20), id='not held'),
    ],
)
def test_a_moved_chore_counts_from_the_predecessor_if_it_can(previous: Task, expected: date):
    async def run():
        after = replace(TENTH, schedule=monthly(20))
        held = await due_after(
            TENTH, after, edited=in_2035(1, 3), made=in_2035(2), previous=previous, prev_uid='before'
        )

        assert held == expected

    asyncio.run(run())


@pytest.mark.parametrize(
    ('before', 'after', 'due', 'expected'),
    [
        pytest.param(TENTH, windowed(7), None, date(2035, 1, 17), id='no due date, though the rule gives one'),
        pytest.param(
            UNDATED_TENTH, TENTH, date(2035, 3, 3), date(2035, 1, 10), id='a typed date, though the rule gave none'
        ),
        pytest.param(windowed(14), windowed(2), date(2035, 1, 24), date(2035, 1, 12), id='a narrower window'),
    ],
)
def test_an_edit_of_the_rule_takes_the_schedule_date_from_a_due_date_the_rule_made(
    before: Template, after: Template, due: date | None, expected: date
):
    async def run():
        assert await due_after(before, after, edited=in_2035(12), made=in_2035(2), due=due) == expected

    asyncio.run(run())


@pytest.mark.parametrize(
    ('before', 'after', 'due', 'alarm', 'expected'),
    [
        pytest.param(TENTH, UNDATED_TENTH, date(2035, 1, 10), THEIR_ALARM, (None, None), id='goes'),
        pytest.param(UNDATED_TENTH, TENTH, None, None, (date(2035, 1, 10), ALARM), id='appears'),
        pytest.param(TENTH, windowed(7), date(2035, 1, 10), THEIR_ALARM, (date(2035, 1, 17), THEIR_ALARM), id='moves'),
    ],
)
def test_an_edit_of_the_rule_sets_the_alarm_with_the_due_date(
    before: Template,
    after: Template,
    due: date | None,
    alarm: Alarm | None,
    expected: tuple[date | None, Alarm | None],
):
    async def run():
        world, store = await bins_world(before)
        world.now = in_2035(12)
        await add_made_instance(world, store, in_2035(2), due=due, start=date(2035, 1, 1), alarm=alarm)

        await edit(world, before, after)

        held = world.held('one')
        assert (held.due, held.alarm, held.start) == (*expected, date(2035, 1, 1))

    asyncio.run(run())


NEW_YORK = ZoneInfo('America/New_York')


@pytest.mark.parametrize(
    ('due', 'expected'),
    [
        pytest.param(datetime(2035, 3, 10, 9, tzinfo=TIMEZONE), '2035-03-17T09:00:00-07:00', id="the household's"),
        pytest.param(datetime(2035, 3, 10, 12, tzinfo=NEW_YORK), '2035-03-17T12:00:00-04:00', id="another client's"),
    ],
)
def test_a_moved_due_date_keeps_its_clock_time_and_zone(due: datetime, expected: str):
    async def run():
        held = await due_after(TENTH, windowed(7), edited=in_2035(12), due=due)

        assert isinstance(held, datetime)
        assert (held.isoformat(), held.tzinfo) == (expected, due.tzinfo)

    asyncio.run(run())


@pytest.mark.parametrize(
    ('before', 'after', 'made', 'due', 'expected'),
    [
        pytest.param(UNDATED_TENTH, TENTH, in_2035(2), None, date(2035, 1, 2), id='gaining a deadline'),
        pytest.param(TENTH, windowed(7), in_2035(2), date(2035, 1, 5), date(2035, 1, 12), id='a window'),
        pytest.param(
            TENTH, replace(TENTH, schedule=monthly(20)), in_2035(2), date(2035, 3, 3), date(2035, 3, 3), id='postponed'
        ),
        pytest.param(
            TENTH,
            windowed(7, replace(TENTH, schedule=monthly(20))),
            in_2035(2),
            date(2035, 3, 3),
            date(2035, 3, 10),
            id='a window and a schedule',
        ),
    ],
)
def test_a_one_time_instance_follows_the_due_rule_and_not_the_schedule(
    before: Template, after: Template, made: datetime, due: date | None, expected: date
):
    async def run():
        held = await due_after(before, after, edited=in_2035(12), made=made, due=due, one_time=True)

        assert held == expected

    asyncio.run(run())


def test_an_instance_made_since_the_edit_does_not_get_the_window_twice():
    # the edit was saved half way through a second, and `CREATED` has whole ones
    edited = datetime(2035, 1, 2, 20, 0, 0, 500_000, tzinfo=UTC)
    second = edited.replace(microsecond=0)

    async def run():
        world, store = await bins_world(TENTH)
        world.now = edited
        await add_made_instance(world, store, second - timedelta(seconds=1), 'before', due=date(2035, 1, 10))
        await add_made_instance(world, store, second, 'since', due=date(2035, 1, 17))
        # done once, the day it was made, by the edited template
        await add_made_instance(world, store, second, 'once', due=date(2035, 1, 9), one_time=True)

        await edit(world, TENTH, windowed(7))

        due = {uid: world.held(uid).due for uid in ('before', 'since', 'once')}
        assert due == {'before': date(2035, 1, 17), 'since': date(2035, 1, 17), 'once': date(2035, 1, 9)}
        assert store.updates == ['before']

    asyncio.run(run())


@pytest.mark.parametrize(
    ('before', 'after', 'due', 'start', 'expected'),
    [
        pytest.param(
            TENTH,
            windowed(7),
            date(2035, 1, 10),
            date(2035, 1, 9),
            (date(2035, 1, 17), date(2035, 1, 9)),
            id='stays before the new due date',
        ),
        pytest.param(
            windowed(14),
            windowed(2),
            date(2035, 1, 24),
            date(2035, 1, 20),
            (date(2035, 1, 12), date(2035, 1, 12)),
            id='after the new due date',
        ),
        pytest.param(
            UNDATED_TENTH,
            TENTH,
            None,
            datetime(2035, 1, 1, 9, tzinfo=TIMEZONE),
            (date(2035, 1, 10), date(2035, 1, 10)),
            id='a time beside a new day',
        ),
    ],
)
def test_the_start_is_kept_unless_it_cannot_stand_beside_the_new_due_date(
    before: Template, after: Template, due: date | None, start: DueDate, expected: tuple[date, date]
):
    async def run():
        world, store = await bins_world(before)
        world.now = in_2035(12)
        await add_made_instance(world, store, in_2035(2), due=due, start=start)

        await edit(world, before, replace(after, summary='New'))

        held = world.held('one')
        assert (held.due, held.start, held.summary) == (*expected, 'New')

    asyncio.run(run())


def test_an_edit_that_gives_the_due_date_held_writes_nothing():
    async def run():
        world, store = await bins_world(TENTH)
        world.now = in_2035(12)
        # a start that could not be written beside the due date is no reason to
        await add_made_instance(world, store, in_2035(2), due=date(2035, 1, 10), start=date(2035, 1, 20))

        await edit(world, TENTH, replace(TENTH, schedule=monthly(10, date(2035, 1, 5))))

        assert store.updates == []

    asyncio.run(run())


def test_a_window_past_the_year_9999_leaves_the_due_date(caplog: pytest.LogCaptureFixture):
    async def run():
        held = await due_after(TENTH, windowed(7), edited=in_2035(12), due=date(9999, 12, 30))

        assert held == date(9999, 12, 30)

    asyncio.run(run())
    assert warnings(caplog) == ["no new due date can be worked out for task 'one' of template 'bins'"]


ROTATING = replace(BINS, assignee=RotationAssignee(('a', 'b', 'c')))


@pytest.mark.parametrize(
    ('rule', 'expected'),
    [pytest.param(FixedAssignee('b'), 'b', id='a fixed member'), pytest.param(NoAssignee(), None, id='nobody')],
)
def test_a_new_rule_without_turns_reaches_every_open_instance(rule: AssigneeRule, expected: str | None):
    async def run():
        world, _ = await bins_world(ROTATING)
        _ = await add_instance(world, 'claimed', assignee='c')
        _ = await add_instance(world, 'unassigned')
        _ = await add_instance(world, 'once', assignee='a', one_time=True)

        await edit(world, ROTATING, replace(ROTATING, assignee=rule))

        held = [world.held(uid).assignee for uid in ('claimed', 'unassigned', 'once')]
        assert held == [expected, expected, expected]

    asyncio.run(run())


@pytest.mark.parametrize(
    'after',
    [
        pytest.param(replace(ROTATING, summary='New'), id='a title edit'),
        pytest.param(replace(ROTATING, schedule=IN_THREE_DAYS), id='a schedule edit'),
    ],
)
def test_an_edit_that_leaves_the_rule_leaves_every_assignee(after: Template):
    async def run():
        world, _ = await bins_world(ROTATING)
        _ = await add_instance(world, 'claimed', assignee='c')
        _ = await add_instance(world, 'once', one_time=True)

        await edit(world, ROTATING, after)

        assert (world.held('claimed').assignee, world.held('once').assignee) == ('c', None)

    asyncio.run(run())


@pytest.mark.parametrize('added', [('older', 'newer'), ('newer', 'older')], ids=['the older first', 'the newer first'])
@pytest.mark.parametrize('dated_by', ['created', 'prev_uid'])
def test_a_new_rotation_deals_the_open_instances_oldest_first(dated_by: str, added: tuple[str, str]):
    async def run():
        world, store = await bins_world()
        _ = await world.state.create(predecessor(template_id='bins', assignee='a'))
        # `older` is the greater UID, so the UIDs alone give the wrong order
        for uid in added:
            if dated_by == 'created':
                created = datetime(2027, 1, {'older': 2, 'newer': 3}[uid], tzinfo=UTC)
                await add_made_instance(world, store, created, uid, assignee='c')
            else:
                _ = await add_instance(world, uid, assignee='c', prev_uid={'older': 'before', 'newer': 'older'}[uid])

        await edit(world, BINS, ROTATING)

        assert (world.held('older').assignee, world.held('newer').assignee) == ('b', 'c')
        assert assignee_in_turn(ROTATING, world.state.tasks(), HOUSEHOLD, just_finished=None) == 'a'

    asyncio.run(run())


def test_one_time_instances_get_the_same_turn_and_use_none_up():
    async def run():
        world, _ = await bins_world()
        _ = await world.state.create(predecessor(template_id='bins', assignee='a'))
        _ = await add_instance(world, 'once', one_time=True)
        # `older` is the greater UID, so the UIDs alone give the wrong order
        _ = await add_instance(world, 'older', prev_uid='before')
        _ = await add_instance(world, 'newer', prev_uid='older')
        _ = await add_instance(world, 'again', one_time=True)

        await edit(world, BINS, ROTATING)

        held = [world.held(uid).assignee for uid in ('older', 'newer', 'once', 'again')]
        assert held == ['b', 'c', 'a', 'a']

    asyncio.run(run())


def test_an_edit_of_the_rule_and_the_window_is_one_write():
    async def run():
        world, store = await bins_world(TENTH)
        world.now = in_2035(12)
        await add_made_instance(world, store, in_2035(2), due=date(2035, 1, 10))

        await edit(world, TENTH, windowed(7, replace(TENTH, assignee=FixedAssignee('b'))))

        assert (world.held('one').assignee, world.held('one').due) == ('b', date(2035, 1, 17))
        assert store.updates == ['one']

    asyncio.run(run())
