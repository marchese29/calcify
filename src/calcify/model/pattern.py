"""The pattern of a calendar schedule: the value of an RRULE. Only this module knows ``dateutil``."""

import re
from datetime import date, datetime
from datetime import time as TimeOfDay
from itertools import islice

from dateutil.rrule import rrulestr

_PART = re.compile(r'([A-Za-z]+)=([A-Za-z0-9,+-]+)')
_WEEKDAY = re.compile(r'([+-]?\d*)(?:MO|TU|WE|TH|FR|SA|SU)', re.ASCII)
_NAMES = frozenset({'FREQ', 'INTERVAL', 'BYMONTH', 'BYMONTHDAY', 'BYYEARDAY', 'BYWEEKNO', 'BYDAY', 'BYSETPOS', 'WKST'})
_FREQUENCIES = frozenset({'DAILY', 'WEEKLY', 'MONTHLY', 'YEARLY'})

# the library ignores some numbers out of range, and fails on others only months into a search
_NUMBERS = {
    'BYMONTH': range(1, 13),
    'BYMONTHDAY': range(-31, 32),
    'BYYEARDAY': range(-366, 367),
    'BYWEEKNO': range(-53, 54),
    'BYSETPOS': range(-366, 367),
}

_START_YEARS = range(1900, 2200)
# the calendar repeats every 400 years, so moving the start by this changes no point and leaves at most 499 to search
_YEARS_AHEAD = 19 * 400


def check_pattern(pattern: str, starts: date):
    """Raises ``ValueError`` unless ``pattern``, from ``starts``, repeats."""
    _check_text(pattern)
    if starts.year not in _START_YEARS:
        raise ValueError(f'the start is not in the years 1900 to 2199: {starts}')
    moved = datetime(starts.year + _YEARS_AHEAD, starts.month, starts.day)
    if len(list(islice(rrulestr(pattern, dtstart=moved), 2))) < 2:
        raise ValueError(f'the pattern does not repeat: {pattern!r}')


def first_point(pattern: str, starts: date, day: date, *, inclusive: bool) -> date | None:
    """The first point of a checked ``pattern`` from ``starts`` that is after ``day``, or on it if ``inclusive``.

    ``None`` if there is none up to the end of the year 9999.
    """
    rule = rrulestr(pattern, dtstart=datetime.combine(starts, TimeOfDay.min))
    try:
        point = rule.after(datetime.combine(day, TimeOfDay.min), inc=inclusive)
    except ValueError:
        # some patterns raise this at the end of the year 9999, where most just stop
        return None
    return None if point is None else point.date()


def _check_text(pattern: str):
    """Refuses what the library would accept, hang on or fail on later."""
    parts: dict[str, str] = {}
    for text in pattern.split(';'):
        match = _PART.fullmatch(text)
        if match is None:
            raise ValueError(f'not NAME=VALUE: {text!r}')
        name, value = match[1].upper(), match[2].upper()
        if name not in _NAMES or name in parts:
            raise ValueError(f'an unknown or repeated part: {name}')
        parts[name] = value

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
