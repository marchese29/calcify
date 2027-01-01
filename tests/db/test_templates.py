"""Storing templates."""

import hashlib
import json
from collections.abc import Iterator, Sequence
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from calcify.db import Database, NoSuchTemplate
from calcify.db.schema import MIGRATIONS, Migration, open_database
from calcify.model.duration import CalendarDuration, Months
from calcify.model.schedules import due_of, first_occurrence, next_occurrence
from calcify.model.tasks import Alarm, Member
from calcify.model.templates import (
    AfterCompletionSchedule,
    CalendarSchedule,
    CreateAction,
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
    WeekendRule,
)
from tests.support.clock import Clock

BARE = Template(
    id='bare',
    summary='Water plants',
    description=None,
    priority=0,
    categories=(),
    alarm=None,
    list_id='chores',
    schedule=NoSchedule(),
    due_rule=NoDeadline(),
    assignee=NoAssignee(),
    on_completed=(),
)

FULL = Template(
    id='full',
    summary='Bins out',
    description='Green bin too',
    priority=1,
    categories=('home', 'outside'),
    alarm=Alarm(CalendarDuration(1, 7200)),
    list_id='chores',
    schedule=CalendarSchedule('FREQ=WEEKLY;BYDAY=TU', date(2026, 1, 6), time(19, 30)),
    due_rule=DueWindow(CalendarDuration(7)),
    assignee=RotationAssignee(('sam', 'dan')),
    on_completed=(
        CreateAction('full', ScheduleDue(), None),
        CreateAction('bare', OffsetDue(CalendarDuration(2, 14400)), 'garden'),
        UpdateAction('bare', InstanceChanges(summary='Bins in', assignee='sam')),
    ),
)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / 'calcify.db'


@pytest.fixture
def database(path: Path) -> Iterator[Database]:
    with closing(Database(path)) as database:
        yield database


def _reopened(path: Path, template: Template) -> Template | None:
    with closing(Database(path)) as database:
        database.add_template(template)
    with closing(Database(path)) as database:
        return database.template(template.id)


@pytest.mark.parametrize(
    'template',
    [
        FULL,
        BARE,
        replace(BARE, schedule=CalendarSchedule('FREQ=DAILY', date(2026, 1, 6))),
        replace(BARE, schedule=CalendarSchedule('FREQ=DAILY', date(2026, 1, 6), weekend=WeekendRule.BEFORE)),
        replace(BARE, schedule=CalendarSchedule('FREQ=DAILY', date(2026, 1, 6), weekend=WeekendRule.AFTER)),
        replace(BARE, schedule=CalendarSchedule('FREQ=DAILY', None)),
        replace(BARE, schedule=AfterCompletionSchedule(CalendarDuration(4), time(8))),
        replace(BARE, schedule=AfterCompletionSchedule(CalendarDuration(seconds=3600))),
        replace(BARE, schedule=AfterCompletionSchedule(Months(3), time(8))),
        replace(BARE, assignee=FixedAssignee('dan')),
        replace(BARE, due_rule=SameDay()),
    ],
    ids=[
        'every-field',
        'optional-fields-empty',
        'calendar',
        'calendar-weekend-before',
        'calendar-weekend-after',
        'calendar-without-a-first-date',
        'after-completion-at-a-time',
        'after-completion',
        'after-completion-in-months',
        'fixed',
        'same-day',
    ],
)
def test_a_template_reads_back_equal_after_reopening(path: Path, template: Template):
    assert _reopened(path, template) == template


@pytest.mark.parametrize(
    'changes',
    [
        InstanceChanges(),
        InstanceChanges(summary='Bins in'),
        InstanceChanges(description='Both bins'),
        InstanceChanges(description=None),
        InstanceChanges(priority=0),
        InstanceChanges(priority=1),
        InstanceChanges(categories=()),
        InstanceChanges(categories=('home',)),
        InstanceChanges(alarm=Alarm(CalendarDuration(seconds=600))),
        InstanceChanges(alarm=None),
        InstanceChanges(assignee='sam'),
        InstanceChanges(assignee=None),
    ],
    ids=repr,
)
def test_each_change_reads_back_as_kept_set_or_cleared(path: Path, changes: InstanceChanges):
    template = replace(BARE, on_completed=(UpdateAction('bare', changes),))

    # KEEP equals only itself, so this also tells a kept field from a set or cleared one.
    assert _reopened(path, template) == template


def test_days_stay_apart_from_seconds_and_actions_keep_their_order(path: Path):
    actions = tuple(
        CreateAction(template_id, OffsetDue(CalendarDuration(1, 90000)), None) for template_id in ('c', 'a', 'b')
    )

    assert _reopened(path, replace(BARE, on_completed=actions)) == replace(BARE, on_completed=actions)


def _insert_row(path: Path, template_id: str, definition: object):
    with closing(open_database(path)) as connection:
        _ = connection.execute('INSERT INTO templates VALUES (?, ?)', (template_id, json.dumps(definition)))


def test_a_row_in_the_stored_format_reads_as_its_template(database: Database, path: Path):
    row = {
        'summary': 'Bins out',
        'description': None,
        'priority': 5,
        'categories': ['home'],
        'alarm': 'P1DT2H',
        'list_id': 'chores',
        'schedule': {
            'kind': 'calendar',
            'pattern': 'FREQ=WEEKLY',
            'starts': '2026-01-06',
            'time': '19:30:00',
            'weekend': 'before',
        },
        'due_rule': {'kind': 'window', 'length': 'P7D'},
        'assignee': {'kind': 'rotation', 'members': ['dan', 'sam']},
        'on_completed': [
            {'kind': 'create', 'template_id': 'bins', 'due': {'kind': 'offset', 'offset': 'PT4H'}, 'list_id': None},
            {'kind': 'create', 'template_id': 'bins', 'due': {'kind': 'schedule'}, 'list_id': 'garden'},
            {
                'kind': 'update',
                'template_id': 'other',
                'changes': {
                    'summary': 'Bins in',
                    'description': 'Both bins',
                    'priority': 1,
                    'categories': ['garden'],
                    'alarm': 'PT10M',
                    'assignee': 'sam',
                },
            },
        ],
    }
    _insert_row(path, 'bins', row)

    assert database.template('bins') == Template(
        id='bins',
        summary='Bins out',
        description=None,
        priority=5,
        categories=('home',),
        alarm=Alarm(CalendarDuration(1, 7200)),
        list_id='chores',
        schedule=CalendarSchedule('FREQ=WEEKLY', date(2026, 1, 6), time(19, 30), WeekendRule.BEFORE),
        due_rule=DueWindow(CalendarDuration(7)),
        assignee=RotationAssignee(('dan', 'sam')),
        on_completed=(
            CreateAction('bins', OffsetDue(CalendarDuration(seconds=14400)), None),
            CreateAction('bins', ScheduleDue(), 'garden'),
            UpdateAction(
                'other',
                InstanceChanges(
                    summary='Bins in',
                    description='Both bins',
                    priority=1,
                    categories=('garden',),
                    alarm=Alarm(CalendarDuration(seconds=600)),
                    assignee='sam',
                ),
            ),
        ),
    )


@pytest.mark.parametrize(
    ('stored', 'schedule'),
    [
        (
            {'kind': 'after_completion', 'interval': 'P3D', 'time': '08:00:00'},
            AfterCompletionSchedule(CalendarDuration(3), time(8, 0)),
        ),
        (
            {'kind': 'after_completion', 'interval': 'P3D', 'time': None},
            AfterCompletionSchedule(CalendarDuration(3)),
        ),
        (
            {'kind': 'after_completion', 'interval': 'PT4H', 'time': None},
            AfterCompletionSchedule(CalendarDuration(seconds=4 * 3600)),
        ),
        (
            {'kind': 'after_completion', 'interval': 'P3M', 'time': None},
            AfterCompletionSchedule(Months(3)),
        ),
        ({'kind': 'none'}, NoSchedule()),
    ],
    ids=['after-completion-at-a-time', 'after-completion', 'in-hours', 'in-months', 'none'],
)
def test_each_other_stored_schedule_reads_as_itself(
    database: Database, path: Path, stored: dict[str, str | None], schedule: Schedule
):
    row: dict[str, object] = {
        'summary': 'Water plants',
        'description': None,
        'priority': 0,
        'categories': [],
        'alarm': None,
        'list_id': 'chores',
        'schedule': stored,
        'due_rule': {'kind': 'no_deadline'},
        'assignee': {'kind': 'nobody'},
        'on_completed': [],
    }
    _insert_row(path, 'bare', row)

    assert database.template('bare') == replace(BARE, schedule=schedule)


def test_a_row_that_cant_be_read_isnt_removed(database: Database, path: Path):
    _insert_row(path, 'broken', {})

    with pytest.raises(ValueError):
        _ = database.remove_template('broken')

    with closing(open_database(path)) as connection:
        assert connection.execute('SELECT id, definition FROM templates').fetchall() == [('broken', '{}')]


def test_templates_are_listed_by_id(database: Database):
    assert database.templates() == ()

    database.add_template(FULL)
    database.add_template(BARE)

    assert database.templates() == (BARE, FULL)
    assert database.template('nothing') is None


def test_replacing_a_template_changes_only_it(database: Database):
    database.add_template(FULL)
    database.add_template(BARE)
    renamed = replace(BARE, summary='Feed plants')

    database.replace_template(renamed)

    assert database.templates() == (renamed, FULL)


def test_removing_a_template_returns_it_and_leaves_the_others(database: Database):
    database.add_template(FULL)
    database.add_template(BARE)

    assert database.remove_template('full') == FULL

    assert database.templates() == (BARE,)


def test_an_unknown_template_cant_be_replaced_or_removed(database: Database):
    database.add_template(BARE)

    with pytest.raises(NoSuchTemplate):
        database.replace_template(FULL)
    with pytest.raises(NoSuchTemplate):
        _ = database.remove_template('full')

    assert database.templates() == (BARE,)
    assert issubclass(NoSuchTemplate, LookupError)


def test_a_database_from_before_templates_keeps_its_rows_and_can_store_one(path: Path, clock: Clock):
    with closing(open_database(path, MIGRATIONS[:2])) as connection:
        _ = connection.execute("INSERT INTO members (id, sub, name) VALUES ('dan', 'sub-1', 'Dan')")
        _ = connection.execute(
            "INSERT INTO sessions VALUES (?, 'dan', ?)", (hashlib.sha256(b'old-token').digest(), clock.now + 60)
        )

    with closing(Database(path, clock=clock)) as database:
        database.add_template(BARE)

        assert database.members() == (Member('dan', 'Dan'),)
        assert database.member_for_token('old-token') == Member('dan', 'Dan')
        assert database.templates() == (BARE,)


def test_the_kept_fields_are_left_out_of_the_row(database: Database, path: Path):
    database.add_template(replace(BARE, on_completed=(UpdateAction('bare', InstanceChanges(priority=1)),)))

    with closing(open_database(path)) as connection:
        stored = json.loads(connection.execute('SELECT definition FROM templates').fetchone()[0])

    assert stored['on_completed'][0]['changes'] == {'priority': 1}


# The steps before the one that moves the assignee rule, and rows as the release with them wrote them.
BEFORE_THE_MOVE = MIGRATIONS[:4]

NOBODY: dict[str, object] = {'kind': 'nobody'}
FIXED: dict[str, object] = {'kind': 'fixed', 'member': 'dan'}
ROTATING: dict[str, object] = {'kind': 'rotation', 'members': ['sam', 'gone', 'dan']}


def _old_create(template_id: str, rule: dict[str, object], list_id: str | None = None) -> dict[str, object]:
    due = {'kind': 'schedule'}
    return {'kind': 'create', 'template_id': template_id, 'due': due, 'list_id': list_id, 'assignee': rule}


def _old_update(template_id: str, changes: dict[str, object]) -> dict[str, object]:
    return {'kind': 'update', 'template_id': template_id, 'changes': changes}


def _old_row(*actions: dict[str, object]) -> dict[str, object]:
    return {
        'summary': 'Say "bins" in the café 🗑️',
        'description': None,
        'priority': 5,
        'categories': ['home'],
        'alarm': 'P1DT2H',
        'list_id': 'chores',
        'schedule': {'kind': 'none'},
        'on_completed': list(actions),
        'apply_edits_to_open_instances': True,
    }


def _insert_old_rows(path: Path, *rows: tuple[str, dict[str, object]], before: Sequence[Migration] = BEFORE_THE_MOVE):
    """Puts the rows in a database with only the steps ``before``, as compact JSON with raw UTF-8."""
    with closing(open_database(path, before)) as connection:
        for template_id, row in rows:
            definition = json.dumps(row, ensure_ascii=False, separators=(',', ':'))
            _ = connection.execute('INSERT INTO templates VALUES (?, ?)', (template_id, definition))


def _migrated(
    path: Path, *rows: tuple[str, dict[str, object]], before: Sequence[Migration] = BEFORE_THE_MOVE
) -> dict[str, Any]:
    """The rows as JSON, after they are put in an old database and it is opened. Each must read as a template."""
    _insert_old_rows(path, *rows, before=before)
    with closing(Database(path)) as database:
        assert [template.id for template in database.templates()] == sorted(template_id for template_id, _ in rows)
    with closing(open_database(path)) as connection:
        stored = connection.execute('SELECT id, definition FROM templates').fetchall()
    return {template_id: json.loads(definition) for template_id, definition in stored}


def _without_the_setting(row: dict[str, object]) -> dict[str, object]:
    """``row`` as the step that removes the setting for open instances leaves it."""
    return {key: value for key, value in row.items() if key != 'apply_edits_to_open_instances'}


def test_an_old_row_holds_its_accents_and_emoji_unescaped(path: Path):
    _insert_old_rows(path, ('m', _old_row()))

    with closing(open_database(path, BEFORE_THE_MOVE)) as connection:
        stored = connection.execute('SELECT definition FROM templates').fetchone()[0]

    assert 'café 🗑️' in stored
    assert '\\u' not in stored


def test_a_template_that_creates_itself_takes_the_rule_of_its_first_such_action(path: Path):
    own = _old_row(
        _old_update('m', {'assignee': 'sam'}),
        _old_create('other', NOBODY),
        _old_create('m', FIXED),
        _old_create('m', ROTATING),
    )
    smaller = _old_row(_old_create('m', NOBODY))

    migrated = _migrated(path, ('m', own), ('a', smaller), ('other', _old_row()))

    assert migrated['m']['assignee'] == FIXED


def test_a_template_takes_else_the_rule_of_the_first_action_of_the_smallest_template_that_creates_it(path: Path):
    migrated = _migrated(
        path,
        ('c', _old_row(_old_create('m', NOBODY))),
        ('b', _old_row(_old_update('m', {}), _old_create('m', ROTATING), _old_create('m', FIXED))),
        ('m', _old_row()),
    )

    assert migrated['m']['assignee'] == ROTATING


def test_a_template_that_nothing_creates_gets_nobody(path: Path):
    migrated = _migrated(
        path,
        ('a', _old_row(_old_update('m', {'assignee': 'sam'}))),
        ('m', _old_row(_old_create('a', FIXED))),
    )

    assert migrated['m']['assignee'] == NOBODY


@pytest.mark.parametrize('rule', [NOBODY, FIXED, ROTATING], ids=['nobody', 'fixed', 'rotation'])
def test_each_kind_of_rule_is_carried_over_whole(path: Path, rule: dict[str, object]):
    assert _migrated(path, ('m', _old_row(_old_create('m', rule))))['m']['assignee'] == rule


def test_the_move_leaves_every_other_field_as_it_was(path: Path):
    updates = (_old_update('m', {'assignee': None, 'description': None}), _old_update('m', {'assignee': 'sam'}))
    creates = tuple(_old_create('m', FIXED, list_id=f'list-{number}') for number in range(10))
    old = _old_row(*updates, *creates)

    migrated = _migrated(path, ('m', old))

    ruleless = [{key: value for key, value in action.items() if key != 'assignee'} for action in creates]
    # the due rule is a later step's
    added = {'assignee': FIXED, 'due_rule': {'kind': 'no_deadline'}}
    assert migrated['m'] == _without_the_setting(old | added | {'on_completed': [*updates, *ruleless]})


def test_an_old_database_with_no_templates_opens_and_a_second_opening_changes_nothing(path: Path):
    open_database(path, BEFORE_THE_MOVE).close()

    with closing(Database(path)) as database:
        assert database.templates() == ()
    before = path.read_bytes()
    with closing(Database(path)) as database:
        assert database.templates() == ()

    assert path.read_bytes() == before


def test_a_new_template_is_stored_in_the_shape_of_a_migrated_one(path: Path, tmp_path: Path):
    migrated = _migrated(path, ('bare', _old_row(_old_create('bare', ROTATING))))['bare']

    new = tmp_path / 'new.db'
    with closing(Database(path)) as database:
        template = database.template('bare')
    assert template is not None
    with closing(Database(new)) as database:
        database.add_template(template)
    with closing(open_database(new)) as connection:
        stored = json.loads(connection.execute('SELECT definition FROM templates').fetchone()[0])

    assert stored == migrated


# The steps before the one that adds the due rule, and rows as the release with them wrote them.
BEFORE_THE_DUE_RULE = MIGRATIONS[:5]

LA = ZoneInfo('America/Los_Angeles')


def _ruled_row(schedule: dict[str, object]) -> dict[str, object]:
    return _old_row() | {'schedule': schedule, 'assignee': ROTATING}


def _calendar_schedule(time: str | None) -> dict[str, object]:
    schedule: dict[str, object] = {'kind': 'calendar', 'pattern': 'FREQ=WEEKLY;BYDAY=TU', 'starts': '2035-01-02'}
    return schedule | {'time': time}


def _after_schedule(interval: str) -> dict[str, object]:
    return {'kind': 'after_completion', 'interval': interval, 'time': None}


# Each with the due date of a Start on 2035-01-04, and of the instance after one due on the 9th and done on the 10th,
# as the release before the due rule gave them.
OLD_DUE_DATES = [
    pytest.param({'kind': 'none'}, 'no_deadline', None, None, id='none'),
    pytest.param(_calendar_schedule(None), 'same_day', '2035-01-09', '2035-01-16', id='calendar'),
    pytest.param(
        _calendar_schedule('19:30:00'),
        'same_day',
        '2035-01-09T19:30:00-08:00',
        '2035-01-16T19:30:00-08:00',
        id='calendar at a time',
    ),
    pytest.param(_after_schedule('P4D'), 'same_day', '2035-01-04', '2035-01-14', id='days after completion'),
    pytest.param(
        _after_schedule('PT4H'), 'same_day', '2035-01-04', '2035-01-10T16:00:00-08:00', id='hours after completion'
    ),
]


@pytest.mark.parametrize(('schedule', 'rule', 'first', 'following'), OLD_DUE_DATES)
def test_an_old_row_gets_the_due_rule_that_keeps_its_due_dates(
    path: Path, schedule: dict[str, object], rule: str, first: str | None, following: str | None
):
    migrated = _migrated(path, ('m', _ruled_row(schedule)), before=BEFORE_THE_DUE_RULE)

    # the weekend rule is a later step's
    added = {'weekend': 'keep'} if schedule['kind'] == 'calendar' else {}
    assert migrated['m'] == _without_the_setting(_ruled_row(schedule | added)) | {'due_rule': {'kind': rule}}
    with closing(Database(path)) as database:
        template = database.template('m')
    assert template is not None
    started = due_of(first_occurrence(template.schedule, template.due_rule, today=date(2035, 1, 4), timezone=LA))
    completed = due_of(
        next_occurrence(
            template.schedule,
            template.due_rule,
            finished=datetime(2035, 1, 10, 12, tzinfo=LA),
            previous_due=date(2035, 1, 9),
            previous_rule=template.due_rule,
            timezone=LA,
        )
    )
    assert [None if due is None else due.isoformat() for due in (started, completed)] == [first, following]


def test_a_second_opening_after_the_due_rule_is_added_changes_nothing(path: Path):
    _insert_old_rows(path, ('m', _ruled_row(_calendar_schedule(None))), before=BEFORE_THE_DUE_RULE)
    Database(path).close()
    before = path.read_bytes()

    Database(path).close()

    assert path.read_bytes() == before


# The steps before the one that adds the weekend rule.
BEFORE_THE_WEEKEND_RULE = MIGRATIONS[:6]

SAME_DAY: dict[str, object] = {'kind': 'same_day'}


def test_an_old_calendar_row_keeps_its_weekend_dates(path: Path):
    schedule: dict[str, object] = {
        'kind': 'calendar',
        'pattern': 'FREQ=WEEKLY;BYDAY=SA',
        'starts': '2035-01-06',
        'time': '19:30:00',
    }
    old = _ruled_row(schedule) | {'due_rule': SAME_DAY}

    migrated = _migrated(path, ('m', old), before=BEFORE_THE_WEEKEND_RULE)

    assert migrated['m'] == _without_the_setting(old) | {'schedule': schedule | {'weekend': 'keep'}}
    with closing(Database(path)) as database:
        template = database.template('m')
    assert template is not None
    first = first_occurrence(template.schedule, template.due_rule, today=date(2035, 1, 2), timezone=LA)
    assert due_of(first) == datetime(2035, 1, 6, 19, 30, tzinfo=LA)


@pytest.mark.parametrize(
    'schedule',
    [{'kind': 'none'}, {'kind': 'after_completion', 'interval': 'P4D', 'time': None}],
    ids=['none', 'after completion'],
)
def test_a_row_of_another_kind_gets_no_weekend_rule(path: Path, schedule: dict[str, object]):
    old = _ruled_row(schedule) | {'due_rule': SAME_DAY}

    assert _migrated(path, ('m', old), before=BEFORE_THE_WEEKEND_RULE) == {'m': _without_the_setting(old)}


# The steps before the one that removes the setting for open instances.
BEFORE_THE_SETTING_WENT = MIGRATIONS[:7]


def test_each_old_row_loses_the_setting_and_nothing_else(path: Path):
    weekly = _calendar_schedule('19:30:00') | {'weekend': 'before'}
    on = _ruled_row(weekly) | {'due_rule': {'kind': 'window', 'length': 'P7D'}}
    off = _ruled_row({'kind': 'none'}) | {'due_rule': SAME_DAY, 'apply_edits_to_open_instances': False}

    migrated = _migrated(path, ('off', off), ('on', on), before=BEFORE_THE_SETTING_WENT)

    assert migrated == {'off': _without_the_setting(off), 'on': _without_the_setting(on)}
    with closing(Database(path)) as database:
        assert [template.summary for template in database.templates()] == ['Say "bins" in the café 🗑️'] * 2
    before = path.read_bytes()
    Database(path).close()
    assert path.read_bytes() == before
