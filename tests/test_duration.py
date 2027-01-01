from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from calcify.model.duration import CalendarDuration, Months, parse_interval

CHICAGO = ZoneInfo('America/Chicago')


@pytest.mark.parametrize(
    ('text', 'duration', 'written'),
    [
        ('P1DT2H', CalendarDuration(1, 7200), 'P1DT2H'),
        ('P2W', CalendarDuration(14), 'P14D'),
        ('PT25H', CalendarDuration(seconds=90000), 'PT25H'),
        ('PT90M', CalendarDuration(seconds=5400), 'PT1H30M'),
        ('PT1H30S', CalendarDuration(seconds=3630), 'PT1H0M30S'),
        ('-P1DT5M', CalendarDuration(-1, -300), '-P1DT5M'),
        ('+P0D', CalendarDuration(), 'PT0S'),
    ],
)
def test_parse_and_write(text: str, duration: CalendarDuration, written: str):
    assert CalendarDuration.parse(text) == duration
    assert str(duration) == written


@pytest.mark.parametrize('text', ['', 'P', 'PT', 'P1DT', 'P1M', 'P1H', 'PT1D', '1D', 'PT0.5S'])
def test_parse_refuses_what_is_no_duration(text: str):
    with pytest.raises(ValueError, match='not a duration'):
        CalendarDuration.parse(text)


@pytest.mark.parametrize(
    ('text', 'interval'),
    [('P1M', Months(1)), ('P1200M', Months(1200)), ('PT3M', CalendarDuration(seconds=180))],
)
def test_an_interval_is_months_or_a_duration(text: str, interval: CalendarDuration | Months):
    assert parse_interval(text) == interval
    assert str(interval) == text


@pytest.mark.parametrize(
    'text',
    ['P0M', 'P1201M', '-P1M', 'P1M2D', 'P1Y', 'PM', f'P{"9" * 5000}M'],
    ids=['zero', 'too many', 'signed', 'with days', 'years', 'no count', '5000 digits'],
)
def test_an_interval_that_is_refused(text: str):
    with pytest.raises(ValueError):
        parse_interval(text)


@pytest.mark.parametrize(
    ('day', 'count', 'after'),
    [
        (date(2035, 1, 31), 1, date(2035, 2, 28)),
        (date(2036, 1, 31), 1, date(2036, 2, 29)),
        (date(2035, 11, 30), 3, date(2036, 2, 29)),
        (date(2035, 12, 15), 1, date(2036, 1, 15)),
        (date(9999, 11, 30), 1, date(9999, 12, 30)),
    ],
)
def test_months_after_a_day(day: date, count: int, after: date):
    assert Months(count).after(day) == after


def test_months_do_not_pass_the_year_9999():
    with pytest.raises(OverflowError):
        Months(1).after(date(9999, 12, 1))


def test_the_days_and_the_time_have_one_sign():
    with pytest.raises(ValueError, match='opposite signs'):
        CalendarDuration(1, -1)


# 02:30 doesn't happen in Chicago on 2027-03-14, and 01:30 happens twice on 2026-11-01
@pytest.mark.parametrize(
    ('earlier', 'later', 'duration'),
    [
        (datetime(2026, 10, 31, 17, tzinfo=UTC), datetime(2026, 11, 1, 12, tzinfo=CHICAGO), 'P1D'),
        (datetime(2027, 3, 13, 18, tzinfo=UTC), datetime(2027, 3, 14, 12, tzinfo=CHICAGO), 'P1D'),
        (datetime(2026, 11, 1, 6, 30, tzinfo=UTC), datetime(2026, 11, 1, 1, 30, fold=1, tzinfo=CHICAGO), 'PT1H'),
        (datetime(2027, 3, 14, 8, 30, tzinfo=UTC), datetime(2027, 3, 15, 2, 30, tzinfo=CHICAGO), 'P1D'),
    ],
    ids=['fall', 'spring', 'in the repeated hour', 'onto the skipped hour'],
)
def test_between_counts_whole_days_on_the_calendar(earlier: datetime, later: datetime, duration: str):
    between = CalendarDuration.between(earlier, later)

    assert str(between) == duration
    assert (-between).after(later) == earlier
