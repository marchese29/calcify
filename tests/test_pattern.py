from datetime import date

import pytest

from calcify.model.pattern import WeekendRule, check_pattern, first_allowed, first_point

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
        # February has no 30th, so its last day stands in
        'FREQ=DAILY;BYMONTH=2;BYMONTHDAY=30',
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
        ('FREQ=DAILY;BYMONTH=2;BYMONTHDAY=-30', STARTS),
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


@pytest.mark.parametrize(
    'pattern',
    [
        'FREQ=DAILY;INTERVAL=7;BYDAY=MO',
        'FREQ=MONTHLY',
        'FREQ=YEARLY;INTERVAL=4;BYMONTH=2;BYMONTHDAY=29',
    ],
)
def test_accepts_a_pattern_without_a_first_date(pattern: str):
    check_pattern(pattern, None)


@pytest.mark.parametrize(
    'pattern',
    [
        # one point only
        'FREQ=DAILY;INTERVAL=99999999',
        # neither ever falls
        'FREQ=DAILY;BYMONTH=2;BYMONTHDAY=-30',
        'FREQ=DAILY;BYSETPOS=2',
    ],
)
def test_refuses_a_pattern_without_a_first_date_that_does_not_repeat(pattern: str):
    with pytest.raises(ValueError, match='does not repeat'):
        check_pattern(pattern, None)


@pytest.mark.parametrize('starts', [STARTS, None])
def test_the_search_for_points_is_bounded(starts: date | None):
    # the second point is 400 years after the first, further than the search reaches
    with pytest.raises(ValueError, match='does not repeat'):
        check_pattern('FREQ=YEARLY;INTERVAL=400', starts)


def points(pattern: str, starts: date, count: int, weekend: WeekendRule = WeekendRule.KEEP) -> list[str]:
    """The first ``count`` points on or after ``starts``, each the first after the one before it."""
    found: list[str] = []
    day, inclusive = starts, True
    for _ in range(count):
        point = first_point(pattern, starts, day, weekend=weekend, inclusive=inclusive)
        assert point is not None
        found.append(point.isoformat())
        day, inclusive = point, False
    return found


@pytest.mark.parametrize(
    ('pattern', 'starts', 'expected'),
    [
        (
            'FREQ=MONTHLY;BYMONTHDAY=31',
            date(2035, 1, 1),
            ['2035-01-31', '2035-02-28', '2035-03-31', '2035-04-30'],
        ),
        ('FREQ=MONTHLY;BYMONTHDAY=31', date(2036, 2, 1), ['2036-02-29', '2036-03-31']),
        ('FREQ=MONTHLY;BYMONTHDAY=30', date(2035, 1, 1), ['2035-01-30', '2035-02-28', '2035-03-30', '2035-04-30']),
        ('FREQ=MONTHLY;BYMONTHDAY=29', date(2035, 1, 1), ['2035-01-29', '2035-02-28', '2035-03-29', '2035-04-29']),
        ('FREQ=MONTHLY;BYMONTHDAY=29', date(2036, 2, 1), ['2036-02-29', '2036-03-29']),
        # the day comes from the first date, and comes back after a short month
        ('FREQ=MONTHLY', date(2035, 1, 31), ['2035-01-31', '2035-02-28', '2035-03-31', '2035-04-30']),
        ('FREQ=YEARLY', date(2032, 2, 29), ['2032-02-29', '2033-02-28', '2034-02-28', '2035-02-28', '2036-02-29']),
        (
            'FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=29',
            date(2032, 2, 29),
            ['2032-02-29', '2033-02-28', '2034-02-28', '2035-02-28', '2036-02-29'],
        ),
        # only the day comes from the first date when the months are named
        ('FREQ=YEARLY;BYMONTH=2,4', date(2035, 1, 31), ['2035-02-28', '2035-04-30', '2036-02-29']),
        ('FREQ=MONTHLY;INTERVAL=3', date(2035, 11, 30), ['2035-11-30', '2036-02-29', '2036-05-30']),
        (
            'FREQ=MONTHLY;BYMONTHDAY=29,30,31',
            date(2035, 1, 30),
            ['2035-01-30', '2035-01-31', '2035-02-28', '2035-03-29', '2035-03-30', '2035-03-31'],
        ),
        ('FREQ=MONTHLY;BYMONTHDAY=15,31', date(2035, 1, 1), ['2035-01-15', '2035-01-31', '2035-02-15', '2035-02-28']),
        ('FREQ=MONTHLY;BYMONTHDAY=-2,31', date(2035, 1, 1), ['2035-01-30', '2035-01-31', '2035-02-27', '2035-02-28']),
        # the last day of a month counts only when it is a Friday
        ('FREQ=MONTHLY;BYMONTHDAY=31;BYDAY=FR', date(2035, 1, 1), ['2035-08-31', '2035-11-30']),
        ('freq=monthly;bymonthday=31', date(2035, 2, 1), ['2035-02-28', '2035-03-31']),
        ('freq=monthly', date(2035, 1, 31), ['2035-01-31', '2035-02-28']),
        # these give what the library gives
        ('FREQ=MONTHLY', date(2035, 1, 28), ['2035-01-28', '2035-02-28', '2035-03-28']),
        ('FREQ=MONTHLY;BYMONTHDAY=-1', date(2035, 1, 31), ['2035-01-31', '2035-02-28', '2035-03-31']),
        ('FREQ=MONTHLY;BYMONTHDAY=-31', date(2035, 1, 1), ['2035-01-01', '2035-03-01', '2035-05-01']),
        ('FREQ=MONTHLY;BYDAY=-1FR', date(2035, 1, 31), ['2035-02-23', '2035-03-30']),
        ('FREQ=YEARLY;BYYEARDAY=60', date(2035, 1, 31), ['2035-03-01', '2036-02-29']),
        ('FREQ=YEARLY;BYWEEKNO=1', date(2035, 12, 31), ['2035-12-31', '2036-01-01']),
        (
            'FREQ=MONTHLY;BYMONTHDAY=28,29,30,31;BYSETPOS=-1',
            date(2035, 1, 1),
            ['2035-01-31', '2035-02-28', '2035-03-31'],
        ),
        ('FREQ=MONTHLY;BYMONTHDAY=31;BYSETPOS=1', date(2035, 1, 1), ['2035-01-31', '2035-03-31']),
    ],
)
def test_the_points_of_a_pattern(pattern: str, starts: date, expected: list[str]):
    assert points(pattern, starts, len(expected)) == expected


@pytest.mark.parametrize(('inclusive', 'expected'), [(True, date(2035, 2, 28)), (False, date(2035, 3, 31))])
def test_a_day_fallen_back_to_is_counted_if_inclusive(inclusive: bool, expected: date):
    day = date(2035, 2, 28)
    point = first_point(
        'FREQ=MONTHLY;BYMONTHDAY=31', date(2035, 1, 1), day, weekend=WeekendRule.KEEP, inclusive=inclusive
    )

    assert point == expected


# 31 March 2035 is a Saturday
@pytest.mark.parametrize(
    ('weekend', 'third'),
    [(WeekendRule.KEEP, '2035-03-31'), (WeekendRule.BEFORE, '2035-03-30'), (WeekendRule.AFTER, '2035-04-02')],
)
def test_a_point_on_a_weekend_is_moved_by_the_weekend_rule(weekend: WeekendRule, third: str):
    expected = ['2035-01-31', '2035-02-28', third, '2035-04-30', '2035-05-31']

    assert points('FREQ=MONTHLY;BYMONTHDAY=31', date(2035, 1, 1), 5, weekend) == expected


# 1 January 2035 is a Monday
@pytest.mark.parametrize('weekend', [WeekendRule.BEFORE, WeekendRule.AFTER])
def test_points_moved_to_the_same_day_count_once(weekend: WeekendRule):
    expected = ['2035-01-01', '2035-01-02', '2035-01-03', '2035-01-04', '2035-01-05', '2035-01-08', '2035-01-09']

    assert points('FREQ=DAILY', date(2035, 1, 1), len(expected), weekend) == expected


@pytest.mark.parametrize(
    ('weekend', 'day', 'moved'),
    [
        (WeekendRule.BEFORE, date(2035, 1, 6), date(2035, 1, 5)),
        (WeekendRule.BEFORE, date(2035, 1, 7), date(2035, 1, 5)),
        (WeekendRule.AFTER, date(2035, 1, 6), date(2035, 1, 8)),
        (WeekendRule.AFTER, date(2035, 1, 7), date(2035, 1, 8)),
        *((weekend, date(2035, 1, number), date(2035, 1, number)) for weekend in WeekendRule for number in range(1, 6)),
        (WeekendRule.KEEP, date(2035, 1, 6), date(2035, 1, 6)),
        (WeekendRule.KEEP, date(2035, 1, 7), date(2035, 1, 7)),
    ],
)
def test_only_a_weekend_day_is_moved(weekend: WeekendRule, day: date, moved: date):
    assert weekend.moved(day) == moved


@pytest.mark.parametrize(
    ('pattern', 'day', 'first'),
    [
        # a Sunday, which would move to before itself
        ('FREQ=MONTHLY', date(2035, 9, 16), date(2035, 9, 17)),
        # a Saturday, which the pattern names
        ('FREQ=WEEKLY;BYDAY=SA', date(2035, 1, 6), date(2035, 1, 13)),
    ],
)
def test_the_first_allowed_day_is_not_moved_to_before_the_day(pattern: str, day: date, first: date):
    assert first_allowed(pattern, day, weekend=WeekendRule.BEFORE) == first


def test_a_moved_day_may_lie_before_the_first_date():
    # a Saturday
    starts = date(2035, 9, 1)

    point = first_point(
        'FREQ=MONTHLY;BYMONTHDAY=1', starts, date(2035, 8, 15), weekend=WeekendRule.BEFORE, inclusive=True
    )

    assert point == date(2035, 8, 31)
