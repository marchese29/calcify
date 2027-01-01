"""A task's one-time mark, in ``X-CALCIFY-ONE-TIME``, and when it was created and last modified."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from calcify.codec import create
from calcify.model.tasks import Task, TaskStatus
from tests.codec.ics import HOUSEHOLD, NOW, STAMP, change, named, read, save, vtodo

ONE_TIME = 'X-CALCIFY-ONE-TIME:yes'
OLD_STAMP = '20261201T120000Z'
CREATED = 'CREATED;TZID=Europe/Berlin:20261101T090000'
DONE = 'COMPLETED:20261205T120000Z'


def stored(*lines: str) -> str:
    return vtodo(*lines, f'DTSTAMP:{OLD_STAMP}', f'LAST-MODIFIED:{OLD_STAMP}')


def written(*lines: str, added: Sequence[str] = ()) -> str:
    """``stored(*lines)`` after an edit that added the lines ``added``."""
    return vtodo(*lines, f'DTSTAMP:{STAMP}', f'LAST-MODIFIED:{STAMP}', *added)


@pytest.mark.parametrize(
    ('lines', 'one_time'),
    [
        pytest.param((ONE_TIME,), True, id='yes'),
        pytest.param((), False, id='none'),
        pytest.param(('X-CALCIFY-ONE-TIME:',), False, id='empty'),
        pytest.param(('X-CALCIFY-ONE-TIME:no',), False, id='no'),
        pytest.param(('X-CALCIFY-ONE-TIME:YES',), False, id='upper case'),
    ],
)
def test_the_one_time_mark_is_read(lines: tuple[str, ...], one_time: bool):
    assert read(vtodo(*lines)).one_time is one_time


@pytest.mark.parametrize(
    ('written_as', 'instant'),
    [
        pytest.param(':20261205T120000Z', datetime(2026, 12, 5, 12, tzinfo=UTC), id='UTC'),
        pytest.param(';TZID=Europe/Berlin:20261205T120000', datetime(2026, 12, 5, 11, tzinfo=UTC), id='TZID'),
        pytest.param(':20261205T120000', datetime(2026, 12, 5, 12, tzinfo=HOUSEHOLD), id='floating'),
        pytest.param(';VALUE=DATE:20261205', datetime(2026, 12, 5, tzinfo=HOUSEHOLD), id='day'),
    ],
)
def test_the_times_are_read(written_as: str, instant: datetime):
    task = read(vtodo(f'CREATED{written_as}', f'LAST-MODIFIED{written_as}'))

    assert (task.created, task.modified) == (instant, instant)


def test_a_task_without_times_has_none():
    task = read(vtodo())

    assert (task.created, task.modified) == (None, None)


@pytest.mark.parametrize(
    ('lines', 'day'),
    [
        pytest.param(('LAST-MODIFIED:20261202T000000Z', 'DTSTAMP:20261203T000000Z'), 2, id='both'),
        pytest.param(('DTSTAMP:20261203T000000Z',), 3, id='missing'),
        pytest.param(('LAST-MODIFIED:', 'DTSTAMP:20261203T000000Z'), 3, id='empty'),
        pytest.param(('LAST-MODIFIED:junk', 'DTSTAMP:20261203T000000Z'), 3, id='junk'),
        pytest.param(('LAST-MODIFIED:junk', 'DTSTAMP:junk'), None, id='neither'),
    ],
)
def test_modified_falls_back_to_dtstamp(lines: tuple[str, ...], day: int | None):
    assert read(vtodo(*lines)).modified == (None if day is None else datetime(2026, 12, day, tzinfo=UTC))


@pytest.mark.parametrize(
    'junk',
    [
        pytest.param(':junk', id='no time'),
        pytest.param(';TZID=a,b:20261205T120000', id='two zones'),
    ],
)
def test_times_that_cannot_be_read_leave_the_task_readable_and_editable(junk: str):
    created = f'CREATED{junk}'
    ics = vtodo('SUMMARY:Old', created, f'LAST-MODIFIED{junk}', f'DTSTAMP{junk}')

    task = read(ics)
    saved = save(ics, replace(task, summary='New'))

    assert (task.summary, task.created, task.modified) == ('Old', None, None)
    assert saved == vtodo('SUMMARY:New', created, f'LAST-MODIFIED:{STAMP}', f'DTSTAMP:{STAMP}')


def test_create_writes_created_from_now():
    old = datetime(2020, 1, 1, tzinfo=UTC)
    task = Task(list_id='home', uid='abc', etag='"etag-1"', summary='x', created=old, modified=old)

    ics = create(task, now=NOW.replace(microsecond=5), timezone=HOUSEHOLD)

    assert ics == vtodo(f'DTSTAMP:{STAMP}', f'CREATED:{STAMP}', 'SUMMARY:x', 'STATUS:NEEDS-ACTION').replace(
        'VERSION:2.0\r\n', 'VERSION:2.0\r\nPRODID:-//calcify//calcify//EN\r\n'
    )
    assert (read(ics).created, read(ics).modified) == (NOW, NOW)


@pytest.mark.parametrize('lines', [(CREATED,), ()], ids=['with a zone', 'none'])
def test_update_leaves_created_as_it_was(lines: tuple[str, ...]):
    saved = change(stored('SUMMARY:Old', *lines), summary='New', created=NOW, modified=None)

    assert saved == written('SUMMARY:New', *lines)


def test_new_times_alone_rewrite_nothing():
    ics = stored(CREATED)

    assert change(ics, created=NOW, modified=NOW) == ics


def test_create_writes_the_one_time_mark_only_when_set():
    task = read(vtodo())

    marked = create(replace(task, one_time=True), now=NOW, timezone=HOUSEHOLD)
    unmarked = create(task, now=NOW, timezone=HOUSEHOLD)

    assert named(marked, 'X-CALCIFY-ONE-TIME') == [ONE_TIME]
    assert named(unmarked, 'X-CALCIFY-ONE-TIME') == []


@pytest.mark.parametrize(
    ('before', 'one_time', 'expected'),
    [
        pytest.param((), True, written(added=[ONE_TIME]), id='set'),
        pytest.param((ONE_TIME,), False, written(), id='cleared'),
        pytest.param(('X-CALCIFY-ONE-TIME:no',), True, written(ONE_TIME), id='unknown replaced'),
    ],
)
def test_a_new_mark_writes_only_its_own_line(before: tuple[str, ...], one_time: bool, expected: str):
    assert change(stored(*before), one_time=one_time) == expected


def test_an_unknown_mark_survives_another_edit():
    saved = change(stored('SUMMARY:Old', 'X-CALCIFY-ONE-TIME:no'), summary='New')

    assert saved == written('SUMMARY:New', 'X-CALCIFY-ONE-TIME:no')


@pytest.mark.parametrize(
    ('before', 'fields', 'expected'),
    [
        pytest.param(
            ('STATUS:NEEDS-ACTION',),
            {'status': TaskStatus.COMPLETED, 'completed': datetime(2026, 12, 5, 12, tzinfo=UTC)},
            written('STATUS:COMPLETED', ONE_TIME, added=[DONE]),
            id='completed',
        ),
        pytest.param(
            ('STATUS:COMPLETED', DONE),
            {'status': TaskStatus.NEEDS_ACTION, 'completed': None},
            written('STATUS:NEEDS-ACTION', ONE_TIME),
            id='reopened',
        ),
        pytest.param(
            ('STATUS:NEEDS-ACTION',),
            {'status': TaskStatus.CANCELLED},
            written('STATUS:CANCELLED', ONE_TIME),
            id='cancelled',
        ),
        pytest.param(('SUMMARY:Old',), {'summary': 'New'}, written('SUMMARY:New', ONE_TIME), id='renamed'),
    ],
)
def test_other_edits_keep_the_mark(before: tuple[str, ...], fields: dict[str, Any], expected: str):
    assert change(stored(*before, ONE_TIME), **fields) == expected


@pytest.mark.parametrize('field', ['created', 'modified'])
def test_tasks_that_differ_only_in_a_time_are_equal(field: str):
    task = read(vtodo())

    assert replace(task, **{field: NOW}) == task
