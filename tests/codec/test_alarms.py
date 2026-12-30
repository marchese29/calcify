from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any

import pytest

from calcify.model.tasks import Alarm
from tests.codec.ics import lines, named, read, save, vtodo

HOUR = timedelta(hours=1)
DUE = 'DUE:20261205T180000Z'
START = 'DTSTART:20261205T120000Z'
END_TRIGGER = 'TRIGGER;RELATED=END:-PT1H'


def valarm(*properties: str, action: str = 'DISPLAY') -> tuple[str, ...]:
    return ('BEGIN:VALARM', f'ACTION:{action}', *properties, 'END:VALARM')


LOCATION = valarm('TRIGGER;VALUE=DATE-TIME:19760401T005545Z', 'X-APPLE-PROXIMITY:ARRIVE')
EMAIL = valarm(END_TRIGGER, action='EMAIL')


@pytest.mark.parametrize(
    ('dates', 'trigger', 'before_due'),
    [
        ((DUE,), 'TRIGGER;RELATED=END:-PT15M', timedelta(minutes=15)),
        ((DUE,), 'TRIGGER;RELATED=END:PT0S', timedelta(0)),
        ((START, DUE), 'TRIGGER:-PT1H', 7 * HOUR),
        ((START, DUE), 'TRIGGER;RELATED=START:PT2H', 4 * HOUR),
        ((START, 'DURATION:PT6H'), 'TRIGGER:-PT1H', 7 * HOUR),
        ((DUE,), 'TRIGGER;VALUE=DATE-TIME:20261205T170000Z', HOUR),
        ((DUE,), 'TRIGGER;VALUE=DATE-TIME:20261205T180000Z', timedelta(0)),
        # midnight in Chicago is 06:00 UTC
        (('DUE;VALUE=DATE:20261205',), 'TRIGGER;VALUE=DATE-TIME:20261205T050000Z', HOUR),
        # a day before noon, across the end of daylight saving
        (
            ('DTSTART;TZID=America/Chicago:20261101T120000', 'DUE;TZID=America/Chicago:20261101T120000'),
            'TRIGGER:-P1D',
            25 * HOUR,
        ),
    ],
    ids=[
        'before the end',
        'at the end',
        'from the start by default',
        'from the start',
        'due from a duration',
        'absolute',
        'absolute at the due time',
        'absolute before a day',
        'whole days are nominal',
    ],
)
def test_before_due(dates: tuple[str, ...], trigger: str, before_due: timedelta):
    assert read(vtodo(*dates, *valarm(trigger))).alarm == Alarm(before_due)


def test_an_audio_alarm_is_read():
    assert read(vtodo(DUE, *valarm(END_TRIGGER, action='AUDIO'))).alarm == Alarm(HOUR)


@pytest.mark.parametrize(
    'properties',
    [
        (DUE, *valarm('TRIGGER;RELATED=END:PT1M')),
        (DUE, *valarm('TRIGGER;VALUE=DATE-TIME:20261205T180001Z')),
        (START, DUE, *valarm('TRIGGER:PT7H')),
        (START, *valarm('TRIGGER:-PT1H')),
        (DUE, *valarm('TRIGGER:-PT1H')),
        (DUE, *valarm(END_TRIGGER, action='NONE')),
        (DUE, *EMAIL),
        (DUE, *valarm()),
        (DUE, *LOCATION),
        (DUE, *valarm('TRIGGER;VALUE=DATE-TIME:19760401T005545Z', 'PROXIMITY:DEPART')),
    ],
    ids=[
        'after the end',
        'absolute after due',
        'from the start to after due',
        'no due date',
        'no start',
        'ACTION NONE',
        'ACTION EMAIL',
        'no trigger',
        'Apple location',
        'location',
    ],
)
def test_an_unreadable_alarm_reads_as_none(properties: tuple[str, ...]):
    assert read(vtodo(*properties)).alarm is None


def test_the_first_readable_alarm_is_the_tasks():
    ics = vtodo(DUE, *LOCATION, *valarm(END_TRIGGER), *valarm('TRIGGER;RELATED=END:-PT2H'))

    assert read(ics).alarm == Alarm(HOUR)


@pytest.mark.parametrize(
    ('before_due', 'written'),
    [(2 * HOUR, '-PT2H'), (timedelta(0), 'P0D'), (timedelta(days=1, minutes=5), '-P1DT5M')],
)
def test_a_changed_alarm_rewrites_only_the_trigger_that_was_read(before_due: timedelta, written: str):
    others = (*LOCATION, *EMAIL)
    ics = vtodo(
        DUE,
        *others,
        *valarm('TRIGGER;VALUE=DATE-TIME:20261205T170000Z', 'X-WR-ALARMUID:one'),
        *valarm('TRIGGER;RELATED=END:-PT3H'),
    )
    task = replace(read(ics), alarm=Alarm(before_due))

    saved = save(ics, task)

    assert read(saved) == task
    assert [line for line in lines(saved) if not line.startswith(('DTSTAMP', 'LAST-MODIFIED'))] == lines(
        ics.replace('TRIGGER;VALUE=DATE-TIME:20261205T170000Z', f'TRIGGER;RELATED=END:{written}')
    )


@pytest.mark.parametrize('due', [datetime(2026, 12, 9, 18, tzinfo=UTC), date(2026, 12, 9)])
def test_moving_due_rewrites_an_absolute_trigger(due: date):
    ics = vtodo(DUE, *valarm('TRIGGER;VALUE=DATE-TIME:20261205T170000Z'))
    task = replace(read(ics), due=due)

    saved = save(ics, task)

    assert read(saved) == task
    assert named(saved, 'TRIGGER') == [END_TRIGGER]


def test_moving_due_leaves_a_trigger_related_to_the_end():
    ics = vtodo(DUE, *valarm('TRIGGER;RELATED=END:-PT60M'))
    task = replace(read(ics), due=datetime(2026, 12, 9, tzinfo=UTC))

    saved = save(ics, task)

    assert read(saved) == task
    assert named(saved, 'TRIGGER') == ['TRIGGER;RELATED=END:-PT60M']


@pytest.mark.parametrize('end', [DUE, 'DURATION:PT6H'])
@pytest.mark.parametrize('start', [datetime(2026, 12, 5, 9, tzinfo=UTC), None])
def test_moving_or_clearing_start_keeps_the_alarm(end: str, start: datetime | None):
    ics = vtodo(START, end, *valarm('TRIGGER:-PT1H'))
    task = replace(read(ics), start=start)

    saved = save(ics, task)

    assert read(saved) == task
    assert named(saved, 'TRIGGER') == ['TRIGGER;RELATED=END:-PT7H']


def test_a_trigger_that_still_means_the_same_is_left_alone():
    ics = vtodo(START, DUE, *valarm('TRIGGER:-PT1H'))
    task = read(ics)
    moved = replace(task, start=datetime(2026, 12, 6, 12, tzinfo=UTC), due=datetime(2026, 12, 6, 18, tzinfo=UTC))

    saved = save(ics, moved)

    assert read(saved) == moved
    assert named(saved, 'TRIGGER') == ['TRIGGER:-PT1H']


def test_nominal_days_are_counted_in_the_zone_the_start_is_written_in():
    ics = vtodo(START, 'DUE:20261205T120000Z', *valarm('TRIGGER:-P1D'))
    # written as noon in Chicago, the day after daylight saving ends
    noon = datetime(2026, 11, 1, 12, tzinfo=timezone(timedelta(hours=-6)))
    task = replace(read(ics), start=noon, due=noon)

    saved = save(ics, task)

    assert read(saved) == task


@pytest.mark.parametrize('unreadable', [(), (*LOCATION, *EMAIL)], ids=['none before', 'beside unreadable ones'])
def test_a_new_alarm_is_appended(unreadable: tuple[str, ...]):
    ics = vtodo(DUE, *unreadable)
    task = replace(read(ics), alarm=Alarm(HOUR), summary='New')

    saved = save(ics, task)

    assert read(saved) == task
    added = valarm('DESCRIPTION:Reminder', END_TRIGGER)
    assert lines(saved)[-len(added) - len(unreadable) - 3 :] == [*unreadable, *added, 'END:VTODO', 'END:VCALENDAR', '']


def test_clearing_the_alarm_removes_every_readable_one():
    ics = vtodo(
        DUE,
        *LOCATION,
        *valarm(END_TRIGGER),
        *EMAIL,
        *valarm('TRIGGER;VALUE=DATE-TIME:20261205T170000Z', 'BEGIN:VLOCATION', 'NAME:x', 'END:VLOCATION'),
    )
    task = replace(read(ics), alarm=None)

    saved = save(ics, task)

    assert read(saved) == task
    assert lines(saved)[7:-3] == [*LOCATION, *EMAIL]


def test_due_and_alarm_can_be_cleared_together():
    ics = vtodo(DUE, *valarm(END_TRIGGER))
    task = replace(read(ics), due=None, alarm=None)

    saved = save(ics, task)

    assert read(saved) == task
    assert 'BEGIN:VALARM' not in saved


@pytest.mark.parametrize(
    ('fields', 'alarm'),
    [
        ({'summary': 'New'}, None),
        # the absolute trigger of 2026-12-06 is now before the due date, so the next decode reports it (epic plan 6)
        ({'due': datetime(2026, 12, 9, tzinfo=UTC)}, Alarm(timedelta(days=3))),
        ({'due': None, 'start': None}, None),
    ],
    ids=['another field', 'a moved due makes one readable', 'cleared dates'],
)
def test_an_alarm_that_reads_as_none_is_left_alone(fields: dict[str, Any], alarm: Alarm | None):
    alarms = (*LOCATION, *EMAIL, *valarm('TRIGGER;VALUE=DATE-TIME:20261206T000000Z'))
    ics = vtodo(START, DUE, *alarms)
    task = replace(read(ics), **fields)

    saved = save(ics, task)

    assert read(saved) == replace(task, alarm=alarm)
    assert lines(saved)[-len(alarms) - 3 : -3] == list(alarms)
