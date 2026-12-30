from datetime import date, time

import pytest

from calcify.model.duration import CalendarDuration
from calcify.model.templates import AfterCompletionSchedule, CalendarSchedule, InvalidSchedule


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
