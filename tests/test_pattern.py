from datetime import date
from time import perf_counter

import pytest

from calcify.model.pattern import check_pattern

# a Tuesday
STARTS = date(2027, 1, 5)
# a Friday
NEW_YEAR = date(2027, 1, 1)


@pytest.mark.parametrize(
    'pattern',
    [
        'FREQ=DAILY',
        'FREQ=WEEKLY;BYDAY=TU',
        'FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,TH;WKST=SU',
        'FREQ=MONTHLY;BYDAY=-1FR',
        'FREQ=MONTHLY;BYMONTHDAY=-1',
        'FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=1',
        'FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=29',
        'freq=daily',
        'FREQ=MONTHLY;BYDAY=5MO',
        'FREQ=MONTHLY;BYDAY=-5MO',
        'FREQ=YEARLY;BYDAY=53MO',
        'FREQ=YEARLY;BYDAY=-53MO',
        'FREQ=YEARLY;BYMONTH=3;BYDAY=5MO',
        'FREQ=YEARLY;BYMONTH=12',
        'FREQ=MONTHLY;BYMONTHDAY=31',
        'FREQ=MONTHLY;BYMONTHDAY=-31',
        'FREQ=YEARLY;BYYEARDAY=366',
        'FREQ=YEARLY;BYYEARDAY=-366',
        'FREQ=YEARLY;BYWEEKNO=53',
        'FREQ=YEARLY;BYWEEKNO=-53',
        # a yearly rule alone has one day a year, so the list gives it a 366th to pick
        'FREQ=YEARLY;BYDAY=MO,TU,WE,TH,FR,SA,SU;BYSETPOS=366',
        'FREQ=YEARLY;BYDAY=MO,TU,WE,TH,FR,SA,SU;BYSETPOS=-366',
    ],
)
def test_accepts_a_pattern_that_repeats(pattern: str):
    check_pattern(pattern, STARTS)


@pytest.mark.parametrize(
    'pattern',
    [
        '',
        'FREQ=DAILY;',
        'BYDAY=TU',
        'FREQ=HOURLY',
        'FREQ=SECONDLY',
        'RRULE:FREQ=DAILY',
        'DTSTART:20270105T000000\nFREQ=DAILY',
        'FREQ=DAILY\nFREQ=WEEKLY',
        'FREQ=DAILY;FREQ=DAILY',
        'FREQ=DAILY;FOO=1',
        'FREQ=DAILY;BYEASTER=0',
        'FREQ=WEEKLY;BYDAY=XX',
        ' FREQ=DAILY',
        'FREQ=DAILY;COUNT=2',
        'FREQ=DAILY;UNTIL=20280101',
        'FREQ=DAILY;BYHOUR=1',
        'FREQ=DAILY;BYMINUTE=1',
        'FREQ=DAILY;BYSECOND=1',
    ],
)
def test_refuses_text_that_is_no_allowed_rule(pattern: str):
    with pytest.raises(ValueError):
        check_pattern(pattern, STARTS)


@pytest.mark.parametrize(
    ('pattern', 'name'),
    [
        ('FREQ=DAILY;INTERVAL=A', 'INTERVAL'),
        (f'FREQ=DAILY;INTERVAL={"9" * 5000}', 'INTERVAL'),
        ('FREQ=YEARLY;BYMONTH=1,,2', 'BYMONTH'),
        ('FREQ=YEARLY;BYMONTH=A', 'BYMONTH'),
        ('FREQ=MONTHLY;BYDAY=-MO', 'BYDAY'),
        (f'FREQ=MONTHLY;BYDAY={"9" * 5000}MO', 'BYDAY'),
    ],
)
def test_refuses_text_that_is_no_number(pattern: str, name: str):
    with pytest.raises(ValueError, match=f'not a number in {name}'):
        check_pattern(pattern, STARTS)


def outside(name: str, *numbers: int) -> list[str]:
    """Each number alone, and after a good one."""
    return [f'FREQ=YEARLY;{name}={value}' for number in numbers for value in (f'{number}', f'1,{number}')]


@pytest.mark.parametrize(
    'pattern',
    [
        'FREQ=DAILY;INTERVAL=0',
        'FREQ=DAILY;INTERVAL=-1',
        *outside('BYMONTH', 0, 13, -1),
        *outside('BYMONTHDAY', 0, 32, -32),
        *outside('BYYEARDAY', 0, 367, -367),
        *outside('BYWEEKNO', 0, 54, -54),
        *outside('BYSETPOS', 0, 367, -367),
        'FREQ=MONTHLY;BYDAY=1MO,8MO',
        'FREQ=MONTHLY;BYDAY=1MO,6MO',
        'FREQ=MONTHLY;BYDAY=1MO,-60MO',
        'FREQ=YEARLY;BYDAY=60MO',
        'FREQ=YEARLY;BYDAY=1MO,54MO',
        'FREQ=YEARLY;BYMONTH=12;BYDAY=1MO,8MO',
        'FREQ=YEARLY;BYMONTH=3;BYDAY=1MO,6MO',
        'FREQ=MONTHLY;BYDAY=0MO',
        'FREQ=DAILY;BYDAY=1TU',
        'FREQ=WEEKLY;BYDAY=1TU',
    ],
)
def test_refuses_a_number_out_of_range(pattern: str):
    with pytest.raises(ValueError, match='out of range|at least 1'):
        check_pattern(pattern, NEW_YEAR)


@pytest.mark.parametrize(
    ('pattern', 'starts'),
    [
        ('FREQ=DAILY;BYMONTH=2;BYMONTHDAY=30', STARTS),
        ('FREQ=DAILY;BYSETPOS=2', STARTS),
        # a Sunday, so every seventh day after it is one too
        ('FREQ=DAILY;INTERVAL=7;BYDAY=MO', date(2027, 1, 3)),
        # one point only
        ('FREQ=DAILY;INTERVAL=99999999', STARTS),
    ],
)
def test_refuses_a_pattern_that_does_not_repeat(pattern: str, starts: date):
    with pytest.raises(ValueError, match='does not repeat'):
        check_pattern(pattern, starts)


def test_the_search_for_points_is_bounded():
    began = perf_counter()
    with pytest.raises(ValueError, match='does not repeat'):
        check_pattern('FREQ=DAILY;BYMONTH=2;BYMONTHDAY=30', STARTS)

    assert perf_counter() - began < 2
