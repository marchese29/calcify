from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

import pytest

from calcify.model.duration import CalendarDuration
from calcify.model.schedules import first_due, next_due, offset_due
from calcify.model.tasks import DueDate
from calcify.model.templates import (
    AfterCompletionSchedule,
    CalendarSchedule,
    InvalidSchedule,
    NoSchedule,
    Schedule,
)

LA = ZoneInfo('America/Los_Angeles')
TUESDAY = date(2027, 1, 5)
TUESDAYS = CalendarSchedule('FREQ=WEEKLY;BYDAY=TU', TUESDAY)


def noon(year: int, month: int, day: int) -> datetime:
    return datetime(year, month, day, 12, tzinfo=LA)


def shown(due: DueDate | None) -> str | None:
    """``due`` with its offset, as ``==`` in one zone does not tell the two passes of 01:30 apart."""
    return None if due is None else due.isoformat()


@pytest.mark.parametrize(
    ('schedule', 'completed', 'previous_due', 'due'),
    [
        # done early, late, and with no previous instance
        (TUESDAYS, noon(2027, 1, 4), TUESDAY, '2027-01-12'),
        (TUESDAYS, noon(2027, 1, 13), TUESDAY, '2027-01-19'),
        (TUESDAYS, noon(2027, 1, 5), None, '2027-01-12'),
        # the days are the household's: both of these are the day before in LA
        (TUESDAYS, datetime(2027, 1, 5, 7, 30, tzinfo=UTC), None, '2027-01-05'),
        (
            CalendarSchedule('FREQ=DAILY', TUESDAY),
            noon(2027, 1, 4),
            datetime(2027, 1, 6, 2, tzinfo=UTC),
            '2027-01-06',
        ),
        # `INTERVAL` counts from `starts`
        (CalendarSchedule('FREQ=WEEKLY;INTERVAL=2;BYDAY=TU', TUESDAY), noon(2027, 1, 5), None, '2027-01-19'),
        (CalendarSchedule('FREQ=WEEKLY;INTERVAL=2;BYDAY=TU', TUESDAY), noon(2027, 1, 12), None, '2027-01-19'),
        (CalendarSchedule('FREQ=MONTHLY', date(2027, 1, 31)), noon(2027, 1, 31), None, '2027-03-31'),
        (CalendarSchedule('FREQ=MONTHLY', date(2027, 1, 31)), noon(2026, 6, 1), None, '2027-01-31'),
        (
            CalendarSchedule('FREQ=WEEKLY;BYDAY=TU', TUESDAY, time(19, 30)),
            noon(2027, 1, 4),
            TUESDAY,
            '2027-01-12T19:30:00-08:00',
        ),
        # a skipped time, then a repeated one
        (
            CalendarSchedule('FREQ=DAILY', TUESDAY, time(2, 30)),
            noon(2027, 3, 13),
            None,
            '2027-03-14T03:30:00-07:00',
        ),
        (
            CalendarSchedule('FREQ=DAILY', date(2026, 10, 1), time(1, 30)),
            noon(2026, 10, 31),
            None,
            '2026-11-01T01:30:00-07:00',
        ),
        # numbered weekdays past the first months
        (CalendarSchedule('FREQ=MONTHLY;BYDAY=1MO,5MO', date(2027, 1, 1)), noon(2027, 12, 31), None, '2028-01-03'),
        (CalendarSchedule('FREQ=YEARLY;BYDAY=53FR', date(2027, 1, 1)), noon(2027, 12, 31), None, '2032-12-31'),
        # nothing left before the year 10000, where the library raises
        (CalendarSchedule('FREQ=WEEKLY;BYDAY=SA', TUESDAY), noon(2027, 1, 5), date(9999, 12, 31), None),
        # after completion, the previous due date plays no part
        (
            AfterCompletionSchedule(CalendarDuration(days=4)),
            datetime(2027, 1, 5, 7, 30, tzinfo=UTC),
            date(2027, 2, 1),
            '2027-01-08',
        ),
        (
            AfterCompletionSchedule(CalendarDuration(days=4), time(8)),
            datetime(2027, 1, 5, 7, 30, tzinfo=UTC),
            date(2027, 2, 1),
            '2027-01-08T08:00:00-08:00',
        ),
        (
            AfterCompletionSchedule(CalendarDuration(seconds=4 * 3600)),
            noon(2027, 1, 5),
            None,
            '2027-01-05T16:00:00-08:00',
        ),
        (NoSchedule(), noon(2027, 1, 5), TUESDAY, None),
    ],
)
def test_next_due(
    schedule: Schedule,
    completed: datetime,
    previous_due: DueDate | None,
    due: str | None,
):
    assert shown(next_due(schedule, completed=completed, previous_due=previous_due, timezone=LA)) == due


@pytest.mark.parametrize(
    ('schedule', 'today', 'due'),
    [
        (TUESDAYS, TUESDAY, '2027-01-05'),
        (TUESDAYS, date(2027, 1, 6), '2027-01-12'),
        (TUESDAYS, date(2026, 12, 1), '2027-01-05'),
        (CalendarSchedule('FREQ=WEEKLY;BYDAY=TU', TUESDAY, time(19, 30)), TUESDAY, '2027-01-05T19:30:00-08:00'),
        (AfterCompletionSchedule(CalendarDuration(days=4)), TUESDAY, '2027-01-05'),
        (AfterCompletionSchedule(CalendarDuration(days=4), time(8)), TUESDAY, '2027-01-05T08:00:00-08:00'),
        (AfterCompletionSchedule(CalendarDuration(seconds=4 * 3600)), TUESDAY, '2027-01-05'),
        (NoSchedule(), TUESDAY, None),
    ],
)
def test_first_due(schedule: Schedule, today: date, due: str | None):
    assert shown(first_due(schedule, today=today, timezone=LA)) == due


@pytest.mark.parametrize(
    ('offset', 'completed', 'due'),
    [
        # the clocks go forward the next night
        (CalendarDuration(days=1), noon(2027, 3, 13), '2027-03-14'),
        (CalendarDuration(seconds=24 * 3600), noon(2027, 3, 13), '2027-03-14T13:00:00-07:00'),
        (CalendarDuration(days=1, seconds=2 * 3600), noon(2027, 3, 13), '2027-03-14T14:00:00-07:00'),
        (CalendarDuration(), noon(2027, 3, 13), '2027-03-13'),
        # the second 01:30
        (CalendarDuration(seconds=3600), datetime(2026, 11, 1, 8, 30, tzinfo=UTC), '2026-11-01T01:30:00-08:00'),
        (CalendarDuration(seconds=3600), datetime(2027, 1, 5, 20, 0, 0, 5, UTC), '2027-01-05T13:00:00-08:00'),
    ],
)
def test_offset_due(offset: CalendarDuration, completed: datetime, due: str):
    assert shown(offset_due(offset, completed=completed, timezone=LA)) == due


@pytest.mark.parametrize('starts', [date(1900, 1, 1), date(2199, 12, 31)])
def test_a_calendar_schedule_starts_in_a_supported_year(starts: date):
    CalendarSchedule('FREQ=DAILY', starts)


@pytest.mark.parametrize(
    ('pattern', 'starts'),
    [
        ('FREQ=DAILY', date(1899, 12, 31)),
        ('FREQ=DAILY', date(2200, 1, 1)),
        ('BYDAY=TU', date(2027, 1, 5)),
        # refused by the library
        ('FREQ=DAILY;WKST=XX', date(2027, 1, 5)),
        ('FREQ=DAILY;BYSETPOS=2', date(2027, 1, 5)),
        # longer than Python turns into a number
        (f'FREQ=DAILY;INTERVAL={"9" * 5000}', date(2027, 1, 5)),
        (f'FREQ=MONTHLY;BYDAY={"9" * 5000}MO', date(2027, 1, 5)),
    ],
)
def test_a_calendar_schedule_that_cannot_give_due_dates_is_invalid(pattern: str, starts: date):
    with pytest.raises(InvalidSchedule):
        CalendarSchedule(pattern, starts)


@pytest.mark.parametrize(
    ('interval', 'at'),
    [
        (CalendarDuration(days=4), None),
        (CalendarDuration(days=4), time(8)),
        (CalendarDuration(seconds=4 * 3600), None),
        (CalendarDuration(days=36525), None),
    ],
)
def test_an_after_completion_schedule_that_gives_due_dates(interval: CalendarDuration, at: time | None):
    AfterCompletionSchedule(interval, at)


@pytest.mark.parametrize(
    ('interval', 'at'),
    [
        (CalendarDuration(), None),
        (CalendarDuration(days=-1), None),
        (CalendarDuration(seconds=24 * 3600), time(8)),
        (CalendarDuration(days=1, seconds=2 * 3600), time(8)),
        (CalendarDuration(days=36526), None),
        (CalendarDuration(seconds=36525 * 86400 + 1), None),
    ],
)
def test_an_after_completion_schedule_that_cannot_give_due_dates_is_invalid(
    interval: CalendarDuration, at: time | None
):
    with pytest.raises(InvalidSchedule):
        AfterCompletionSchedule(interval, at)
