"""Storing templates."""

import hashlib
import json
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from datetime import date, time
from pathlib import Path

import pytest

from calcify.db import Database, NoSuchTemplate
from calcify.db.schema import MIGRATIONS, open_database
from calcify.model.duration import CalendarDuration
from calcify.model.tasks import Alarm, Member
from calcify.model.templates import (
    AfterCompletionSchedule,
    CalendarSchedule,
    CreateAction,
    FixedAssignee,
    InstanceChanges,
    NoAssignee,
    NoSchedule,
    OffsetDue,
    RotationAssignee,
    Schedule,
    ScheduleDue,
    Template,
    UpdateAction,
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
    on_completed=(),
    apply_edits_to_open_instances=False,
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
    on_completed=(
        CreateAction('full', ScheduleDue(), None, FixedAssignee('dan')),
        CreateAction('bare', OffsetDue(CalendarDuration(2, 14400)), 'garden', RotationAssignee(('sam', 'dan'))),
        CreateAction('bare', ScheduleDue(), None, NoAssignee()),
        UpdateAction('bare', InstanceChanges(summary='Bins in', assignee='sam')),
    ),
    apply_edits_to_open_instances=True,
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
        replace(BARE, schedule=AfterCompletionSchedule(CalendarDuration(4), time(8))),
        replace(BARE, schedule=AfterCompletionSchedule(CalendarDuration(seconds=3600))),
    ],
    ids=['every-field', 'optional-fields-empty', 'calendar', 'after-completion-at-a-time', 'after-completion'],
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
        CreateAction(template_id, OffsetDue(CalendarDuration(1, 90000)), None, NoAssignee())
        for template_id in ('c', 'a', 'b')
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
        'schedule': {'kind': 'calendar', 'pattern': 'FREQ=WEEKLY', 'starts': '2026-01-06', 'time': '19:30:00'},
        'on_completed': [
            {
                'kind': 'create',
                'template_id': 'bins',
                'due': {'kind': 'offset', 'offset': 'PT4H'},
                'list_id': None,
                'assignee': {'kind': 'rotation', 'members': ['dan', 'sam']},
            },
            {
                'kind': 'create',
                'template_id': 'bins',
                'due': {'kind': 'schedule'},
                'list_id': 'garden',
                'assignee': {'kind': 'fixed', 'member': 'dan'},
            },
            {
                'kind': 'create',
                'template_id': 'bins',
                'due': {'kind': 'schedule'},
                'list_id': None,
                'assignee': {'kind': 'nobody'},
            },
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
        'apply_edits_to_open_instances': True,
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
        schedule=CalendarSchedule('FREQ=WEEKLY', date(2026, 1, 6), time(19, 30)),
        on_completed=(
            CreateAction('bins', OffsetDue(CalendarDuration(seconds=14400)), None, RotationAssignee(('dan', 'sam'))),
            CreateAction('bins', ScheduleDue(), 'garden', FixedAssignee('dan')),
            CreateAction('bins', ScheduleDue(), None, NoAssignee()),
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
        apply_edits_to_open_instances=True,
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
        ({'kind': 'none'}, NoSchedule()),
    ],
    ids=['after-completion-at-a-time', 'after-completion', 'none'],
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
        'on_completed': [],
        'apply_edits_to_open_instances': False,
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
