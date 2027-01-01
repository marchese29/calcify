"""The pattern of a calendar schedule: the value of an RRULE, and the weekend rule that moves its points. Only this
module knows ``dateutil``."""

import re
from calendar import monthrange
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from datetime import time as TimeOfDay
from enum import StrEnum
from itertools import islice

from dateutil.rrule import rrulestr

_PART = re.compile(r'([A-Za-z]+)=([A-Za-z0-9,+-]+)')
_WEEKDAY = re.compile(r'([+-]?\d*)(?:MO|TU|WE|TH|FR|SA|SU)', re.ASCII)
_NAMES = frozenset({'FREQ', 'INTERVAL', 'BYMONTH', 'BYMONTHDAY', 'BYYEARDAY', 'BYWEEKNO', 'BYDAY', 'BYSETPOS', 'WKST'})
_FREQUENCIES = frozenset({'DAILY', 'WEEKLY', 'MONTHLY', 'YEARLY'})
# the parts that say which days: without one, MONTHLY and YEARLY take the day of the first date
_DAY_PARTS = frozenset({'BYMONTHDAY', 'BYYEARDAY', 'BYWEEKNO', 'BYDAY'})

# the library ignores some numbers out of range, and fails on others only months into a search
_NUMBERS = {
    'BYMONTH': range(1, 13),
    'BYMONTHDAY': range(-31, 32),
    'BYYEARDAY': range(-366, 367),
    'BYWEEKNO': range(-53, 54),
    'BYSETPOS': range(-366, 367),
}

START_YEARS = range(1900, 2200)
"""The years a schedule's first date may be in."""
# the calendar repeats every 400 years, so moving the start by this changes no point and leaves at most 499 to search
_YEARS_AHEAD = 19 * 400
# where a pattern without a first date is tried from: 2000-01-01, moved ahead likewise
_ANY_DAY = date(2000 + _YEARS_AHEAD, 1, 1)


class WeekendRule(StrEnum):
    """What becomes of a schedule date on a Saturday or Sunday."""

    KEEP = 'keep'
    BEFORE = 'before'
    AFTER = 'after'

    def moved(self, day: date) -> date:
        """``day``, or the weekday this rule gives instead of a weekend day."""
        weekday = day.weekday()
        if weekday < 5 or self is WeekendRule.KEEP:
            return day
        # Friday is weekday 4, and the next Monday is 7
        return day + timedelta(days=(4 if self is WeekendRule.BEFORE else 7) - weekday)


def check_pattern(pattern: str, starts: date | None):
    """Raises ``ValueError`` unless ``pattern``, from ``starts``, repeats.

    Without ``starts``, it is tried from a day it allows, its ``INTERVAL`` aside.
    """
    _check_text(pattern)
    if starts is None:
        moved = first_allowed(pattern, _ANY_DAY)
    elif starts.year not in START_YEARS:
        raise ValueError(f'the start is not in the years 1900 to 2199: {starts}')
    else:
        moved = date(starts.year + _YEARS_AHEAD, starts.month, starts.day)
    if moved is None or len(list(islice(_points(_parts(pattern), moved), 2))) < 2:
        raise ValueError(f'the pattern does not repeat: {pattern!r}')


def first_allowed(pattern: str, day: date, *, weekend: WeekendRule = WeekendRule.KEEP) -> date | None:
    """The first day from ``day`` on that ``pattern`` allows, its ``INTERVAL`` aside, and that ``weekend`` does not
    move to before ``day``. It is given as it is, not moved.

    ``None`` if there is none up to the end of the year 9999.
    """
    parts = _parts(pattern)
    _ = parts.pop('INTERVAL', None)
    while weekend.moved(day) < day:
        day += timedelta(days=1)
    try:
        return next(_points(parts, day), None)
    except ValueError:
        # as in `first_point`
        return None


def first_point(pattern: str, starts: date, day: date, *, weekend: WeekendRule, inclusive: bool) -> date | None:
    """The first point of a checked ``pattern`` from ``starts`` that is after ``day``, or on it if ``inclusive``.

    Each point is compared, and given, as the day ``weekend`` moves it to, which can be before ``starts``.

    ``None`` if there is none up to the end of the year 9999.
    """
    days = map(weekend.moved, _points(_parts(pattern), starts))
    try:
        return next((moved for moved in days if moved > day or (inclusive and moved == day)), None)
    except ValueError:
        # some patterns raise this at the end of the year 9999, where most just stop
        return None


def _points(parts: dict[str, str], starts: date) -> Iterator[date]:
    """The points of a pattern from ``starts``. A 29th to 31st that a month lacks falls back to its last day."""
    # BYSETPOS picks by position among the days there are, so such a pattern is used as written
    if 'BYSETPOS' in parts:
        return _library_points(parts, starts)

    parts = _with_implied_day(parts, starts)
    named = [int(text) for text in parts['BYMONTHDAY'].split(',')] if 'BYMONTHDAY' in parts else []
    if max(named, default=0) <= 28:
        return _library_points(parts, starts)

    with_last_day = parts | {'BYMONTHDAY': parts['BYMONTHDAY'] + ',-1'}
    return (point for point in _library_points(with_last_day, starts) if _is_named_or_stands_in(point, named))


def _with_implied_day(parts: dict[str, str], starts: date) -> dict[str, str]:
    """``parts`` with the day, and for YEARLY the month, that the library would take from ``starts`` written out."""
    if parts['FREQ'] not in ('MONTHLY', 'YEARLY') or not parts.keys().isdisjoint(_DAY_PARTS):
        return parts
    implied = {'BYMONTHDAY': str(starts.day)}
    if parts['FREQ'] == 'YEARLY' and 'BYMONTH' not in parts:
        implied['BYMONTH'] = str(starts.month)
    return parts | implied


def _library_points(parts: dict[str, str], starts: date) -> Iterator[date]:
    rule = ';'.join(f'{name}={value}' for name, value in parts.items())
    return (point.date() for point in rrulestr(rule, dtstart=datetime.combine(starts, TimeOfDay.min)))


def _is_named_or_stands_in(point: date, named: list[int]) -> bool:
    """Whether ``point`` is a ``named`` day of its month, or stands in for a later one that the month lacks."""
    length = monthrange(point.year, point.month)[1]
    return point.day in named or point.day - length - 1 in named or (point.day == length and max(named) > length)


def _parts(pattern: str) -> dict[str, str]:
    """The parts of ``pattern``, names and values in upper case."""
    parts: dict[str, str] = {}
    for text in pattern.split(';'):
        match = _PART.fullmatch(text)
        if match is None:
            raise ValueError(f'not NAME=VALUE: {text!r}')
        name, value = match[1].upper(), match[2].upper()
        if name not in _NAMES or name in parts:
            raise ValueError(f'an unknown or repeated part: {name}')
        parts[name] = value
    return parts


def _check_text(pattern: str):
    """Refuses what the library would accept, hang on or fail on later."""
    parts = _parts(pattern)
    frequency = parts.get('FREQ')
    if frequency not in _FREQUENCIES:
        raise ValueError('FREQ must be DAILY, WEEKLY, MONTHLY or YEARLY')
    if _number('INTERVAL', parts.get('INTERVAL', '1')) < 1:
        raise ValueError('INTERVAL must be at least 1')

    for name, allowed in _NUMBERS.items():
        if name in parts:
            for number in (_number(name, text) for text in parts[name].split(',')):
                if number == 0 or number not in allowed:
                    raise ValueError(f'a number out of range in {name}: {parts[name]}')
    if 'BYDAY' in parts:
        _check_weekdays(parts['BYDAY'], frequency, by_month='BYMONTH' in parts)


def _check_weekdays(value: str, frequency: str, *, by_month: bool):
    # the largest number a weekday may carry: it counts within the month, or else within the year
    if frequency == 'MONTHLY' or (frequency == 'YEARLY' and by_month):
        largest = 5
    elif frequency == 'YEARLY':
        largest = 53
    else:
        largest = 0
    for text in value.split(','):
        match = _WEEKDAY.fullmatch(text)
        if match is None:
            raise ValueError(f'not a weekday: {text!r}')
        if match[1] and not 1 <= abs(_number('BYDAY', match[1])) <= largest:
            raise ValueError(f'a number out of range in BYDAY: {text}')


def _number(name: str, text: str) -> int:
    try:
        return int(text)
    except ValueError as error:
        # the text is left out, as it can be thousands of digits long
        raise ValueError(f'not a number in {name}') from error
