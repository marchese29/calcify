from dataclasses import fields, replace
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from calcify.codec import create, decode
from calcify.model.duration import CalendarDuration
from calcify.model.instances import (
    Copied,
    changed_fields,
    changes_of,
    copied,
    new_instance,
    next_after_skip,
    skip_uid,
    with_copied,
)
from calcify.model.ports import UnwritableTask
from calcify.model.tasks import Alarm, DueDate, Member, Task, TaskStatus
from calcify.model.templates import (
    Action,
    ActionDue,
    AfterCompletionSchedule,
    AssigneeRule,
    CalendarSchedule,
    CreateAction,
    DueRule,
    DueWindow,
    FixedAssignee,
    InstanceChanges,
    NoAssignee,
    NoDeadline,
    NoSchedule,
    OffsetDue,
    RotationAssignee,
    SameDay,
    Schedule,
    ScheduleDue,
    Template,
    UpdateAction,
)

LA = ZoneInfo('America/Los_Angeles')
ALARM = Alarm(CalendarDuration(seconds=3600))
TEMPLATE = Template(
    id='bins',
    summary='Bins out',
    description='Both of them',
    priority=5,
    categories=('house', 'outside'),
    alarm=ALARM,
    list_id='home',
    schedule=NoSchedule(),
    due_rule=SameDay(),
    assignee=NoAssignee(),
    on_completed=(),
    apply_edits_to_open_instances=True,
)


def instance(due: DueDate | None) -> Task:
    return new_instance(TEMPLATE, uid='new', list_id='kitchen', due=due, assignee='dan', prev_uid='old')


def test_a_new_instance_is_an_open_task_with_the_fields_of_its_template():
    assert instance(date(2027, 1, 5)) == Task(
        list_id='kitchen',
        uid='new',
        etag='',
        summary='Bins out',
        description='Both of them',
        due=date(2027, 1, 5),
        priority=5,
        categories=('house', 'outside'),
        alarm=ALARM,
        template_id='bins',
        prev_uid='old',
        assignee='dan',
    )


def test_an_instance_with_no_due_date_has_no_alarm():
    assert instance(None).alarm is None


def test_every_copied_field_reaches_the_task():
    values = copied(TEMPLATE)
    task = with_copied(Task(list_id='kitchen', uid='new', etag='', summary='', due=date(2027, 1, 5)), values)

    # the type checker can't tell that a field of `Copied` is never applied
    for field in fields(Copied):
        assert getattr(task, field.name) == getattr(values, field.name), field.name


OTHER_VALUES = Copied(summary='Recycling', description=None, priority=1, categories=(), alarm=None)


def test_every_copied_field_can_be_found_changed_and_carried():
    values = copied(TEMPLATE)

    names = changed_fields(OTHER_VALUES, values)
    changes = changes_of(values, names)

    # the type checker can't tell that a field of `Copied` is missing from `changed_fields` or `changes_of`
    for field in fields(Copied):
        assert field.name in names, field.name
        assert getattr(changes, field.name) == getattr(values, field.name), field.name


@pytest.mark.parametrize('name', [field.name for field in fields(Copied)])
def test_only_a_field_that_differs_is_changed(name: str):
    before = copied(TEMPLATE)
    after = replace(before, **{name: getattr(OTHER_VALUES, name)})

    assert changed_fields(before, after) == {name}


def test_the_changes_leave_every_field_not_named():
    assert changes_of(copied(TEMPLATE), ('priority',)) == InstanceChanges(priority=5)


@pytest.mark.parametrize('due', [date(2027, 1, 5), datetime(2027, 1, 5, 19, 30, tzinfo=LA), None])
def test_the_codec_can_write_a_new_instance(due: DueDate | None):
    task = instance(due)

    ics = create(task, now=datetime(2027, 1, 1, tzinfo=UTC), timezone=LA)

    assert decode(ics, list_id=task.list_id, etag=task.etag, timezone=LA) == task


TUESDAYS = CalendarSchedule('FREQ=WEEKLY;BYDAY=TU', date(2027, 1, 5))
EVERY_THREE_DAYS = AfterCompletionSchedule(CalendarDuration(days=3))
FOUR_HOURS = CalendarDuration(seconds=4 * 3600)
MEMBERS = (Member('a', 'A'), Member('b', 'B'), Member('c', 'C'))
WEDNESDAY = datetime(2027, 1, 20, 12, tzinfo=LA)
DUE = date(2027, 1, 19)


def create_of(template_id: str = 'bins', *, due: ActionDue | None = None, list_id: str | None = None) -> CreateAction:
    return CreateAction(template_id, due or ScheduleDue(), list_id)


def repeating(schedule: Schedule = TUESDAYS, *actions: Action) -> Template:
    """``TEMPLATE`` on ``schedule``, creating itself unless ``actions`` says what it does."""
    return replace(TEMPLATE, schedule=schedule, on_completed=actions or (create_of(),))


def skipped_bin(due: DueDate | None = DUE, *, uid: str = 'bin', assignee: str | None = None) -> Task:
    """An instance with none of the text of its template."""
    return Task(
        list_id='kitchen',
        uid=uid,
        etag='"1"',
        summary='Recycling',
        description='Just the one',
        due=due,
        start=due,
        priority=1,
        categories=('mine',),
        template_id='bins',
        prev_uid='older',
        assignee=assignee,
    )


def after_skip(
    template: Template, instance: Task | None = None, skipped: datetime = WEDNESDAY, others: tuple[Task, ...] = ()
) -> Task:
    """The instance after a skip of ``instance``, when the copy holds it and ``others``."""
    instance = instance or skipped_bin()
    task = next_after_skip(instance, template, MEMBERS, (instance, *others), skipped=skipped, timezone=LA)
    assert task is not None
    return task


@pytest.mark.parametrize(
    ('skipped', 'expected'),
    [
        (WEDNESDAY, date(2027, 1, 26)),
        (datetime(2027, 1, 13, 12, tzinfo=LA), date(2027, 1, 26)),
        (datetime(2027, 2, 3, 12, tzinfo=LA), date(2027, 2, 9)),
    ],
    ids=['late', 'early', 'two points late'],
)
def test_a_calendar_schedule_gives_the_first_point_after_the_skip_and_the_due_day(skipped: datetime, expected: date):
    assert after_skip(repeating(), skipped=skipped).due == expected


@pytest.mark.parametrize('due', [DUE, date(2027, 2, 19)])
def test_an_after_completion_schedule_counts_from_the_skip(due: date):
    assert after_skip(repeating(EVERY_THREE_DAYS), skipped_bin(due)).due == date(2027, 1, 23)


@pytest.mark.parametrize(
    ('schedule', 'rule', 'due'),
    [
        (NoSchedule(), SameDay(), date(2027, 1, 20)),
        (NoSchedule(), DueWindow(CalendarDuration(days=7)), date(2027, 1, 27)),
        # the point on the 26th, due a week after
        (TUESDAYS, DueWindow(CalendarDuration(days=7)), date(2027, 2, 2)),
        (NoSchedule(), NoDeadline(), None),
        (TUESDAYS, NoDeadline(), None),
        (EVERY_THREE_DAYS, NoDeadline(), None),
    ],
    ids=['no schedule', 'no schedule, a window', 'a window', 'none', 'none, calendar', 'none, after completion'],
)
def test_a_skip_applies_the_due_rule(schedule: Schedule, rule: DueRule, due: date | None):
    task = after_skip(replace(repeating(schedule), due_rule=rule))

    assert (task.due, task.alarm) == (due, None if due is None else ALARM)


@pytest.mark.parametrize('schedule', [NoSchedule(), TUESDAYS, EVERY_THREE_DAYS])
def test_an_offset_counts_from_the_skip_whatever_the_schedule(schedule: Schedule):
    template = repeating(schedule, create_of(due=OffsetDue(FOUR_HOURS)))

    assert after_skip(template).due == datetime(2027, 1, 20, 16, tzinfo=LA)


@pytest.mark.parametrize(
    ('skipped', 'expected'),
    [
        (datetime(2027, 1, 27, 7, tzinfo=UTC), date(2027, 2, 2)),
        (datetime(2027, 1, 26, 7, tzinfo=UTC), date(2027, 1, 26)),
    ],
    ids=['still Tuesday', 'still Monday'],
)
def test_the_day_of_the_skip_is_the_households(skipped: datetime, expected: date):
    assert after_skip(repeating(), skipped_bin(None), skipped).due == expected


def test_the_next_instance_is_open_with_the_fields_of_the_template():
    task = after_skip(repeating())

    assert task == Task(
        list_id='home',
        uid=task.uid,
        etag='',
        summary='Bins out',
        description='Both of them',
        due=date(2027, 1, 26),
        start=None,
        status=TaskStatus.NEEDS_ACTION,
        priority=5,
        categories=('house', 'outside'),
        alarm=ALARM,
        template_id='bins',
        prev_uid='bin',
    )


@pytest.mark.parametrize(('named', 'expected'), [(None, 'home'), ('errands', 'errands')])
def test_the_list_is_the_actions_or_else_the_templates(named: str | None, expected: str):
    # the skipped instance is in `kitchen`, which is neither
    assert after_skip(repeating(TUESDAYS, create_of(list_id=named))).list_id == expected


@pytest.mark.parametrize(
    ('rule', 'previous', 'expected'),
    [
        (RotationAssignee(('a', 'b', 'c')), 'b', 'c'),
        (RotationAssignee(('a', 'gone', 'c')), 'a', 'c'),
        (FixedAssignee('gone'), 'a', None),
        (NoAssignee(), 'a', None),
    ],
    ids=['the next turn', 'past a member who is gone', 'a fixed member who is gone', 'nobody'],
)
def test_the_assignee_rule_follows_the_skipped_instance(rule: AssigneeRule, previous: str, expected: str | None):
    template = replace(repeating(), assignee=rule)

    assert after_skip(template, skipped_bin(assignee=previous)).assignee == expected


def test_the_turn_follows_the_newest_instance_not_the_skipped_one():
    template = replace(repeating(), assignee=RotationAssignee(('a', 'b', 'c')))
    newer = replace(skipped_bin(uid='newer', assignee='b'), created=WEDNESDAY)

    assert after_skip(template, skipped_bin(assignee='a'), others=(newer,)).assignee == 'c'


@pytest.mark.parametrize(
    'actions',
    [(), (create_of('other'),), (UpdateAction('bins', InstanceChanges()),)],
    ids=['no actions', 'creates another', 'updates itself'],
)
def test_a_template_that_does_not_create_itself_has_no_next_instance(actions: tuple[Action, ...]):
    template = replace(TEMPLATE, schedule=TUESDAYS, on_completed=actions)

    assert next_after_skip(skipped_bin(), template, MEMBERS, (), skipped=WEDNESDAY, timezone=LA) is None


def test_a_one_time_instance_has_no_next_instance():
    once = replace(skipped_bin(), one_time=True)

    assert next_after_skip(once, repeating(), MEMBERS, (once,), skipped=WEDNESDAY, timezone=LA) is None


def test_the_first_create_of_the_template_itself_is_used():
    template = repeating(
        TUESDAYS,
        create_of('other', list_id='shed'),
        UpdateAction('bins', InstanceChanges()),
        create_of(list_id='errands'),
        create_of(list_id='shed', due=OffsetDue(FOUR_HOURS)),
    )

    task = after_skip(template)

    assert (task.list_id, task.due) == ('errands', date(2027, 1, 26))


def test_the_uid_is_derived_from_the_skipped_uid_alone():
    uid = 'adf2b859-b0fd-5855-a5cb-b25000eedec3'
    edited = replace(repeating(EVERY_THREE_DAYS, create_of(list_id='errands')), summary='Recycling')

    assert after_skip(repeating()).uid == uid
    assert skip_uid(skipped_bin().uid) == uid
    assert after_skip(edited, skipped=datetime(2028, 3, 1, tzinfo=LA)).uid == uid
    assert after_skip(repeating(), skipped_bin(uid='another')).uid != uid


@pytest.mark.parametrize(
    ('template', 'due'),
    [
        (repeating(NoSchedule(), create_of(due=OffsetDue(CalendarDuration(days=3_000_000)))), DUE),
        (repeating(), date(9999, 12, 31)),
        (replace(repeating(), due_rule=DueWindow(CalendarDuration(days=36525))), date(9999, 12, 31)),
    ],
    ids=['an offset past the last year', 'a calendar with no point left', 'a window past the last year'],
)
def test_a_due_date_past_the_last_year_is_unwritable(template: Template, due: date):
    with pytest.raises(UnwritableTask):
        _ = after_skip(template, skipped_bin(due))


def test_a_skip_with_no_point_left_is_unwritable_with_no_deadline():
    # the Tuesday weekly pattern has no point after Friday 31 December 9999
    with pytest.raises(UnwritableTask):
        _ = after_skip(replace(repeating(), due_rule=NoDeadline()), skipped=datetime(9999, 12, 28, 12, tzinfo=LA))


@pytest.mark.parametrize(
    ('rule', 'due'),
    [
        (SameDay(), ScheduleDue()),
        (SameDay(), OffsetDue(FOUR_HOURS)),
        (NoDeadline(), ScheduleDue()),
    ],
    ids=['a day', 'a time', 'none'],
)
def test_the_codec_can_write_the_instance_after_a_skip(rule: DueRule, due: ActionDue):
    task = after_skip(replace(repeating(TUESDAYS, create_of(due=due)), due_rule=rule))

    ics = create(task, now=datetime(2027, 1, 1, tzinfo=UTC), timezone=LA)

    assert decode(ics, list_id=task.list_id, etag=task.etag, timezone=LA) == task
