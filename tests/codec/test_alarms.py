from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from calcify.codec import UnwritableTask, create
from calcify.model.duration import CalendarDuration
from calcify.model.tasks import Alarm, Task
from tests.codec.ics import (
    HOUSEHOLD,
    NOW,
    alarm_before,
    calendar,
    half_broken_zone_vtodo,
    lines,
    named,
    read,
    save,
    vtodo,
)

HOUR = 'PT1H'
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
        ((DUE,), 'TRIGGER;RELATED=END:-PT15M', 'PT15M'),
        ((DUE,), 'TRIGGER;RELATED=END:PT0S', 'PT0S'),
        ((START, DUE), 'TRIGGER:-PT1H', 'PT7H'),
        ((START, DUE), 'TRIGGER;RELATED=START:PT2H', 'PT4H'),
        ((START, 'DURATION:PT6H'), 'TRIGGER:-PT1H', 'PT7H'),
        ((DUE,), 'TRIGGER;VALUE=DATE-TIME:20261205T170000Z', HOUR),
        ((DUE,), 'TRIGGER;VALUE=DATE-TIME:20261205T180000Z', 'PT0S'),
        # midnight in Chicago is 06:00 UTC
        (('DUE;VALUE=DATE:20261205',), 'TRIGGER;VALUE=DATE-TIME:20261205T050000Z', HOUR),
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
    ],
)
def test_before_due(dates: tuple[str, ...], trigger: str, before_due: str):
    assert read(vtodo(*dates, *valarm(trigger))).alarm == alarm_before(before_due)


# Noon in Chicago on the day of each clock change. The day before noon is 25 hours long at the end of daylight saving,
# and 23 at its start.
FALL = 'TZID=America/Chicago:20261101T120000'
SPRING = 'TZID=America/Chicago:20270314T120000'
FALL_Z = '20261101T180000Z'
SPRING_Z = '20270314T170000Z'
NOON_BEFORE_FALL = '20261031T170000Z'
NOON_BEFORE_SPRING = '20270313T180000Z'


@pytest.mark.parametrize('related', ['END', 'START'])
@pytest.mark.parametrize('due', [FALL, SPRING], ids=['fall', 'spring'])
@pytest.mark.parametrize(
    ('trigger', 'before_due'),
    [('-P1D', 'P1D'), ('-P1DT2H', 'P1DT2H'), ('-PT2H', 'PT2H'), ('-P1W', 'P7D')],
)
def test_a_trigger_counts_calendar_days(related: str, due: str, trigger: str, before_due: str):
    ics = vtodo(f'DTSTART;{due}', f'DUE;{due}', *valarm(f'TRIGGER;RELATED={related}:{trigger}'))

    assert read(ics).alarm == alarm_before(before_due)


@pytest.mark.parametrize(
    ('due', 'fires', 'before_due'),
    [
        (FALL, NOON_BEFORE_FALL, 'P1D'),
        (SPRING, NOON_BEFORE_SPRING, 'P1D'),
        (FALL, '20261031T180000Z', 'PT24H'),
        (SPRING, '20270313T170000Z', 'P1DT1H'),
    ],
    ids=['a day in fall', 'a day in spring', '24 hours in fall', '24 hours in spring'],
)
def test_an_absolute_trigger_is_counted_in_calendar_days(due: str, fires: str, before_due: str):
    ics = vtodo(f'DUE;{due}', *valarm(f'TRIGGER;VALUE=DATE-TIME:{fires}'))

    assert read(ics).alarm == alarm_before(before_due)


@pytest.mark.parametrize('due', [FALL, SPRING], ids=['fall', 'spring'])
def test_a_trigger_in_hours_is_elapsed_time(due: str):
    ics = vtodo(f'DUE;{due}', *valarm('TRIGGER;RELATED=END:-PT25H'))

    assert read(ics).alarm == alarm_before('PT25H')


@pytest.mark.parametrize(
    ('due', 'trigger', 'before_due'),
    [
        # a client counts a day on a UTC due as 24 hours
        (f'DUE:{FALL_Z}', '-P1D', 'PT24H'),
        (f'DUE:{SPRING_Z}', '-P1D', 'P1DT1H'),
        (f'DUE:{FALL_Z}', '-PT25H', 'P1D'),
        # and on a Berlin due as a Berlin day, which has no clock change then
        ('DUE;TZID=Europe/Berlin:20261101T190000', '-P1D', 'PT24H'),
    ],
)
def test_days_are_counted_in_the_zone_the_due_is_written_in(due: str, trigger: str, before_due: str):
    ics = vtodo(due, *valarm(f'TRIGGER;RELATED=END:{trigger}'))

    assert read(ics).alarm == alarm_before(before_due)


def custom_zone(offset: str) -> tuple[str, ...]:
    """A VTIMEZONE called Office that is ``offset`` all year."""
    observance = ('DTSTART:19700101T000000', f'TZOFFSETFROM:{offset}', f'TZOFFSETTO:{offset}')
    return ('BEGIN:VTIMEZONE', 'TZID:Office', 'BEGIN:STANDARD', *observance, 'END:STANDARD', 'END:VTIMEZONE')


def office_vtodo(*properties: str, offset: str = '+0100') -> str:
    return calendar(*custom_zone(offset), 'BEGIN:VTODO', 'UID:abc', *properties, 'END:VTODO')


OFFICE = timezone(timedelta(hours=1))
# Chicago's clocks change on 8 March and 1 November 2026, which Office's never do. Each case is 19:00 in Office on the
# day of a change, with what a day before it in Office is on Chicago's calendar.
OFFICE_DAYS = [
    pytest.param(date(2026, 3, 8), 'P1DT1H', id='spring'),
    pytest.param(date(2026, 11, 1), 'PT24H', id='fall'),
]


@pytest.mark.parametrize('related', ['END', 'START'])
@pytest.mark.parametrize(('day', 'before_due'), OFFICE_DAYS)
def test_a_day_in_a_custom_zone_is_counted_on_its_calendar(related: str, day: date, before_due: str):
    at = f'TZID=Office:{day:%Y%m%d}T190000'
    ics = office_vtodo(f'DTSTART;{at}', f'DUE;{at}', *valarm(f'TRIGGER;RELATED={related}:-P1D'))
    due = datetime(day.year, day.month, day.day, 19, tzinfo=OFFICE)
    fires = due - timedelta(days=1)

    task = read(ics)

    assert task.alarm == alarm_before(before_due)
    assert task.alarm is not None
    assert (-task.alarm.before_due).after(due.astimezone(HOUSEHOLD)) == fires


@pytest.mark.parametrize(
    ('day', 'written', 'fired'),
    [
        # 13:00 CST on 7 March, a day before 13:00 CDT on the 8th
        pytest.param(date(2026, 3, 8), '-PT23H', datetime(2026, 3, 7, 19, tzinfo=UTC), id='spring'),
        # 12:00 CDT on 31 October, a day before 12:00 CST on 1 November
        pytest.param(date(2026, 11, 1), '-PT25H', datetime(2026, 10, 31, 17, tzinfo=UTC), id='fall'),
    ],
)
def test_a_changed_alarm_counts_from_a_due_left_in_a_custom_zone(day: date, written: str, fired: datetime):
    ics = office_vtodo(f'DUE;TZID=Office:{day:%Y%m%d}T190000', *valarm(END_TRIGGER))
    task = replace(read(ics), alarm=alarm_before('P1D'))

    saved = save(ics, task)

    assert read(saved) == task
    assert named(saved, 'TRIGGER') == [f'TRIGGER;RELATED=END:{written}']
    due = datetime(day.year, day.month, day.day, 19, tzinfo=OFFICE)
    assert CalendarDuration.parse(written).after(due) == fired


@pytest.mark.parametrize(('day', 'before_due'), OFFICE_DAYS)
def test_changing_the_title_leaves_a_trigger_on_a_custom_zone_due(day: date, before_due: str):
    ics = office_vtodo(f'DUE;TZID=Office:{day:%Y%m%d}T190000', *valarm('TRIGGER;RELATED=END:-P1D'))
    task = replace(read(ics), summary='New')

    saved = save(ics, task)

    assert read(saved) == task
    assert task.alarm == alarm_before(before_due)
    assert named(saved, 'TRIGGER') == ['TRIGGER;RELATED=END:-P1D']


@pytest.mark.parametrize(
    'trigger',
    [
        'TRIGGER;VALUE=DATE-TIME:00010101T000000Z',
        'TRIGGER;VALUE=DATE-TIME;TZID=Office:00010101T000000',
        'TRIGGER;VALUE=DATE-TIME:99991231T235959Z',
    ],
    ids=['first year', 'before the first year in UTC', 'last year'],
)
def test_a_trigger_at_the_end_of_the_years_there_are_is_unreadable(trigger: str):
    ics = office_vtodo(f'DUE:{FALL_Z}', *valarm(trigger), offset='+1400')

    task = read(ics)
    assert task.alarm is None
    changed = replace(task, summary='New')
    saved = save(ics, changed)

    assert read(saved) == changed
    assert named(saved, 'TRIGGER') == [trigger]


@pytest.mark.parametrize(
    ('due', 'before_due', 'written'),
    [
        (datetime(2026, 11, 1, 12, tzinfo=HOUSEHOLD), 'P1D', '-P1D'),
        (datetime(2027, 3, 14, 12, tzinfo=HOUSEHOLD), 'P1D', '-P1D'),
        (datetime(2026, 11, 1, 12, tzinfo=HOUSEHOLD), 'PT25H', '-PT25H'),
        (date(2026, 11, 2), 'P1D', '-P1D'),
        # a UTC due has no clock change, so the days are written as the hours they last
        (datetime(2026, 11, 1, 18, tzinfo=UTC), 'P1D', '-PT25H'),
        (datetime(2027, 3, 14, 17, tzinfo=UTC), 'P1D', '-PT23H'),
        (datetime(2026, 12, 5, 18, tzinfo=UTC), 'P1D', '-P1D'),
        # nor has Berlin one on these days
        (datetime(2026, 11, 1, 19, tzinfo=ZoneInfo('Europe/Berlin')), 'P1DT30M', '-PT25H30M'),
    ],
)
def test_a_written_alarm_fires_when_calcify_shows_it(due: date, before_due: str, written: str):
    task = Task(list_id='home', uid='abc', etag='"etag-1"', summary='x', due=due, alarm=alarm_before(before_due))

    ics = create(task, now=NOW, timezone=HOUSEHOLD)

    assert named(ics, 'TRIGGER') == [f'TRIGGER;RELATED=END:{written}']
    assert read(ics).alarm == task.alarm


@pytest.mark.parametrize(
    ('due', 'moved', 'written'),
    [
        (FALL, datetime(2026, 12, 9, 12, tzinfo=HOUSEHOLD), '-P1D'),
        (FALL, datetime(2027, 3, 14, 17, tzinfo=UTC), '-PT23H'),
    ],
)
def test_moving_due_keeps_the_alarm_a_day_before(due: str, moved: datetime, written: str):
    ics = vtodo(f'DUE;{due}', *valarm('TRIGGER;RELATED=END:-P1D'))
    task = replace(read(ics), due=moved)

    saved = save(ics, task)

    assert read(saved) == task
    assert named(saved, 'TRIGGER') == [f'TRIGGER;RELATED=END:{written}']


def test_clearing_start_rewrites_a_day_before_it_across_a_clock_change():
    ics = vtodo(f'DTSTART;{FALL}', f'DUE;{FALL}', *valarm('TRIGGER:-P1D'))
    task = replace(read(ics), start=None)

    saved = save(ics, task)

    assert read(saved) == task
    assert named(saved, 'TRIGGER') == ['TRIGGER;RELATED=END:-P1D']


def test_an_alarm_too_long_before_the_due_is_refused():
    ics = vtodo(DUE)
    task = replace(read(ics), alarm=Alarm(CalendarDuration(days=1_000_000)))

    with pytest.raises(UnwritableTask):
        save(ics, task)


def test_an_audio_alarm_is_read():
    assert read(vtodo(DUE, *valarm(END_TRIGGER, action='AUDIO'))).alarm == alarm_before(HOUR)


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
        (DUE, *valarm('TRIGGER:junk')),
        (DUE, *valarm('TRIGGER;RELATED=END:-P')),
        (DUE, *valarm('TRIGGER;RELATED=END:-P999999999999D')),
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
        'malformed trigger',
        'empty duration',
        'before the first year',
    ],
)
def test_an_unreadable_alarm_reads_as_none(properties: tuple[str, ...]):
    assert read(vtodo(*properties)).alarm is None


def test_the_first_readable_alarm_is_the_tasks():
    ics = vtodo(DUE, *LOCATION, *valarm(END_TRIGGER), *valarm('TRIGGER;RELATED=END:-PT2H'))

    assert read(ics).alarm == alarm_before(HOUR)


@pytest.mark.parametrize(
    ('before_due', 'written'),
    [('PT2H', '-PT2H'), ('PT0S', 'PT0S'), ('P1DT5M', '-P1DT5M'), ('PT1H30S', '-PT1H0M30S')],
)
def test_a_changed_alarm_rewrites_only_the_trigger_that_was_read(before_due: str, written: str):
    others = (*LOCATION, *EMAIL)
    ics = vtodo(
        DUE,
        *others,
        *valarm('TRIGGER;VALUE=DATE-TIME:20261205T170000Z', 'X-WR-ALARMUID:one'),
        *valarm('TRIGGER;RELATED=END:-PT3H'),
    )
    task = replace(read(ics), alarm=alarm_before(before_due))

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


def test_an_alarm_reaching_a_broken_part_of_a_vtimezone_is_not_readable():
    ics = half_broken_zone_vtodo(
        'TZOFFSETTO:+0400',
        'TZOFFSETTO:+9999',
        'DUE;TZID=Office:20261205T120000',
        *valarm('TRIGGER;RELATED=END:-P100D'),
    )

    task = read(ics)

    assert (task.due, task.alarm) == (datetime(2026, 12, 5, 9, tzinfo=UTC), None)


def test_a_trigger_is_written_as_elapsed_time_when_its_days_reach_a_broken_part_of_a_vtimezone():
    ics = half_broken_zone_vtodo(
        'TZOFFSETTO:+0400',
        'TZOFFSETTO:+9999',
        'DTSTART;TZID=Office:20260705T120000',
        'DUE;TZID=Office:20261205T120000',
        *valarm('TRIGGER:-PT1H'),
    )
    task = replace(read(ics), start=datetime(2026, 7, 6, 12, tzinfo=HOUSEHOLD))

    saved = save(ics, task)

    assert read(saved) == task
    assert named(saved, 'TRIGGER') == ['TRIGGER;RELATED=END:-PT3665H']


@pytest.mark.parametrize('unreadable', [(), (*LOCATION, *EMAIL)], ids=['none before', 'beside unreadable ones'])
def test_a_new_alarm_is_appended(unreadable: tuple[str, ...]):
    ics = vtodo(DUE, *unreadable)
    task = replace(read(ics), alarm=alarm_before(HOUR), summary='New')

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
        ({'due': datetime(2026, 12, 9, tzinfo=UTC)}, alarm_before('P3D')),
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
