import re
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from calcify import codec
from calcify.model.duration import CalendarDuration, Months
from calcify.model.ports import UnwritableTask, WrongStatus
from calcify.model.schedules import (
    Occurrence,
    due_of,
    first_occurrence,
    followed,
    next_occurrence,
    offset_due,
    one_time_occurrence,
    postponed,
    preview,
    started,
)
from calcify.model.tasks import Alarm, DueDate, Task, TaskStatus
from calcify.model.templates import (
    AfterCompletionSchedule,
    CalendarSchedule,
    DueRule,
    DueWindow,
    InvalidSchedule,
    NoDeadline,
    NoSchedule,
    SameDay,
    Schedule,
    WeekendRule,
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
        (CalendarSchedule('FREQ=MONTHLY', date(2027, 1, 31)), noon(2027, 1, 31), None, '2027-02-28'),
        # done early, with the instance for the last day of a short month open
        (
            CalendarSchedule('FREQ=MONTHLY;BYMONTHDAY=31', date(2035, 1, 1)),
            noon(2035, 2, 20),
            date(2035, 2, 28),
            '2035-03-31',
        ),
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
        (NoSchedule(), datetime(2027, 1, 5, 7, 30, tzinfo=UTC), TUESDAY, '2027-01-04'),
        # months, from the household's day: this is still 31 January
        (AfterCompletionSchedule(Months(1)), datetime(2035, 2, 1, 5, tzinfo=UTC), date(2035, 3, 10), '2035-02-28'),
        (
            AfterCompletionSchedule(Months(1), time(8)),
            noon(2035, 1, 31),
            date(2035, 3, 10),
            '2035-02-28T08:00:00-08:00',
        ),
    ],
)
def test_next_due(
    schedule: Schedule,
    completed: datetime,
    previous_due: DueDate | None,
    due: str | None,
):
    following = next_occurrence(
        schedule, SameDay(), finished=completed, previous_due=previous_due, previous_rule=SameDay(), timezone=LA
    )

    assert shown(due_of(following)) == due


def test_next_occurrence_in_months_past_the_year_9999_overflows():
    schedule = AfterCompletionSchedule(Months(1))

    with pytest.raises(OverflowError):
        next_occurrence(
            schedule, NoDeadline(), finished=noon(9999, 12, 1), previous_due=None, previous_rule=SameDay(), timezone=LA
        )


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
        (NoSchedule(), TUESDAY, '2027-01-05'),
    ],
)
def test_first_due(schedule: Schedule, today: date, due: str | None):
    assert shown(due_of(first_occurrence(schedule, SameDay(), today=today, timezone=LA))) == due


@pytest.mark.parametrize(
    ('schedule', 'today', 'due'),
    [
        (TUESDAYS, date(2027, 1, 8), '2027-01-08'),
        (TUESDAYS, date(2026, 12, 1), '2026-12-01'),
        # a Friday, with no Tuesday left before the year 10000
        (TUESDAYS, date(9999, 12, 31), '9999-12-31'),
        (
            CalendarSchedule('FREQ=WEEKLY;BYDAY=TU', TUESDAY, time(19, 30)),
            date(2027, 1, 8),
            '2027-01-08T19:30:00-08:00',
        ),
        (AfterCompletionSchedule(CalendarDuration(days=4)), date(2027, 1, 8), '2027-01-08'),
        (NoSchedule(), date(2027, 1, 8), '2027-01-08'),
    ],
    ids=['between two points', 'not started', 'no point left', 'at a time', 'after completion', 'no schedule'],
)
def test_a_one_time_instance_is_due_the_day_it_is_made(schedule: Schedule, today: date, due: str):
    occurrence = one_time_occurrence(schedule, SameDay(), today=today, timezone=LA)

    assert (occurrence.schedule_date, shown(occurrence.due)) == (today, due)


A_WEEK = DueWindow(CalendarDuration(days=7))
TENTH = CalendarSchedule('FREQ=MONTHLY;BYMONTHDAY=10', date(2035, 1, 1))


def dates(occurrence: Occurrence | None) -> tuple[str, str | None]:
    """The schedule date and the due date."""
    assert occurrence is not None
    return occurrence.schedule_date.isoformat(), shown(occurrence.due)


def weekly_on_saturday(weekend: WeekendRule) -> CalendarSchedule:
    return CalendarSchedule('FREQ=WEEKLY;BYDAY=SA', date(2035, 1, 6), weekend=weekend)


def every_day(weekend: WeekendRule) -> CalendarSchedule:
    return CalendarSchedule('FREQ=DAILY', date(2035, 1, 1), weekend=weekend)


# 5 January 2035 is a Friday
@pytest.mark.parametrize(
    ('schedule', 'finished', 'previous_due', 'expected'),
    [
        (weekly_on_saturday(WeekendRule.BEFORE), noon(2035, 1, 5), date(2035, 1, 5), '2035-01-12'),
        (weekly_on_saturday(WeekendRule.BEFORE), noon(2035, 1, 6), date(2035, 1, 5), '2035-01-12'),
        (weekly_on_saturday(WeekendRule.AFTER), noon(2035, 1, 6), date(2035, 1, 8), '2035-01-15'),
        (every_day(WeekendRule.AFTER), noon(2035, 1, 5), date(2035, 1, 5), '2035-01-08'),
        (every_day(WeekendRule.AFTER), noon(2035, 1, 8), date(2035, 1, 8), '2035-01-09'),
        (every_day(WeekendRule.BEFORE), noon(2035, 1, 5), date(2035, 1, 5), '2035-01-08'),
    ],
    ids=[
        'before, done on the friday',
        'before, done on the saturday',
        'after, done early on the saturday',
        'daily after, done on friday',
        'daily after, done on monday',
        'daily before, done on friday',
    ],
)
def test_the_next_point_is_compared_as_the_weekend_rule_moves_it(
    schedule: CalendarSchedule, finished: datetime, previous_due: date, expected: str
):
    following = next_occurrence(
        schedule, SameDay(), finished=finished, previous_due=previous_due, previous_rule=SameDay(), timezone=LA
    )

    assert dates(following) == (expected, expected)


@pytest.mark.parametrize(
    ('schedule', 'today', 'expected'),
    [
        (weekly_on_saturday(WeekendRule.AFTER), date(2035, 1, 8), '2035-01-08'),
        (
            CalendarSchedule('FREQ=WEEKLY;BYDAY=SA', date(2035, 1, 13), weekend=WeekendRule.AFTER),
            date(2035, 1, 8),
            '2035-01-15',
        ),
        (
            CalendarSchedule('FREQ=MONTHLY;BYMONTHDAY=1', date(2035, 9, 1), weekend=WeekendRule.BEFORE),
            date(2035, 8, 15),
            '2035-08-31',
        ),
    ],
    ids=[
        'a saturday moved to the day it is started',
        'a saturday whose first date is after the day it is started',
        'a day before the first date',
    ],
)
def test_the_first_occurrence_is_on_the_moved_day(schedule: CalendarSchedule, today: date, expected: str):
    first = first_occurrence(schedule, SameDay(), today=today, timezone=LA)

    assert dates(first) == (expected, expected)


def test_the_window_and_the_time_follow_the_moved_day():
    schedule = CalendarSchedule('FREQ=WEEKLY;BYDAY=SA', date(2035, 1, 6), time(9), WeekendRule.BEFORE)

    first = first_occurrence(schedule, A_WEEK, today=date(2035, 1, 2), timezone=LA)
    on_a_weekend = first_occurrence(schedule, DueWindow(CalendarDuration(days=1)), today=date(2035, 1, 2), timezone=LA)

    assert dates(first) == ('2035-01-05', '2035-01-12T09:00:00-08:00')
    assert dates(on_a_weekend) == ('2035-01-05', '2035-01-06T09:00:00-08:00')


def test_a_one_time_instance_made_on_a_weekend_is_not_moved():
    occurrence = one_time_occurrence(
        weekly_on_saturday(WeekendRule.BEFORE), SameDay(), today=date(2035, 1, 6), timezone=LA
    )

    assert dates(occurrence) == ('2035-01-06', '2035-01-06')


def test_the_first_occurrence_is_due_the_window_after_its_schedule_date():
    first = first_occurrence(TENTH, A_WEEK, today=date(2035, 1, 2), timezone=LA)

    assert dates(first) == ('2035-01-10', '2035-01-17')


@pytest.mark.parametrize(
    ('rule', 'finished', 'previous_due', 'expected'),
    [
        (A_WEEK, noon(2035, 1, 5), date(2035, 1, 17), ('2035-02-10', '2035-02-17')),
        (A_WEEK, noon(2035, 1, 12), date(2035, 1, 17), ('2035-02-10', '2035-02-17')),
        (A_WEEK, noon(2035, 2, 10), date(2035, 1, 17), ('2035-03-10', '2035-03-17')),
        (A_WEEK, noon(2035, 1, 5), None, ('2035-01-10', '2035-01-17')),
        (NoDeadline(), noon(2035, 1, 5), date(2035, 3, 17), ('2035-01-10', None)),
        (A_WEEK, noon(2035, 1, 5), date(1, 1, 3), ('2035-01-10', '2035-01-17')),
    ],
    ids=[
        'done early',
        'done before it was due',
        'done late',
        'no previous due date',
        'no deadline',
        'a previous due date in the year 1',
    ],
)
def test_the_next_point_follows_the_previous_due_date_less_the_window(
    rule: DueRule, finished: datetime, previous_due: date | None, expected: tuple[str, str | None]
):
    following = next_occurrence(
        TENTH, rule, finished=finished, previous_due=previous_due, previous_rule=rule, timezone=LA
    )

    assert dates(following) == expected


def test_the_window_taken_off_is_that_of_the_rule_the_previous_due_date_was_made_by():
    # made due on the 17th by a window of a week, so for the 10th
    daily = CalendarSchedule('FREQ=DAILY', date(2035, 1, 1))
    two_days = DueWindow(CalendarDuration(days=2))

    following = next_occurrence(
        daily, two_days, finished=noon(2035, 1, 5), previous_due=date(2035, 1, 17), previous_rule=A_WEEK, timezone=LA
    )

    assert dates(following) == ('2035-01-11', '2035-01-13')


# The clocks change on 11 March and 4 November 2035.
@pytest.mark.parametrize(
    ('today', 'at', 'due'),
    [
        (date(2035, 3, 5), time(9), '2035-03-12T09:00:00-07:00'),
        (date(2035, 11, 1), time(9), '2035-11-08T09:00:00-08:00'),
        (date(2035, 3, 11), time(2, 30), '2035-03-18T02:30:00-07:00'),
        (date(2035, 3, 4), time(2, 30), '2035-03-11T03:30:00-07:00'),
    ],
    ids=['clocks forward', 'clocks back', 'skipped on the schedule date', 'skipped on the due date'],
)
def test_the_time_of_day_is_put_on_the_due_day(today: date, at: time, due: str):
    schedule = CalendarSchedule('FREQ=DAILY', date(2035, 1, 1), at)

    assert dates(first_occurrence(schedule, A_WEEK, today=today, timezone=LA)) == (today.isoformat(), due)


@pytest.mark.parametrize(
    ('finished', 'expected'),
    [
        (noon(2035, 1, 5), ('2035-01-05', '2035-01-12T16:00:00-08:00')),
        # across the clock change, at the same clock time
        (noon(2035, 3, 8), ('2035-03-08', '2035-03-15T16:00:00-07:00')),
        # the schedule date is the household's day of the moment the interval gives
        (datetime(2035, 1, 5, 22, tzinfo=LA), ('2035-01-06', '2035-01-13T02:00:00-08:00')),
    ],
)
def test_a_window_moves_the_time_that_an_interval_in_hours_gives(finished: datetime, expected: tuple[str, str]):
    every_four_hours = AfterCompletionSchedule(CalendarDuration(seconds=4 * 3600))

    following = next_occurrence(
        every_four_hours, A_WEEK, finished=finished, previous_due=None, previous_rule=SameDay(), timezone=LA
    )

    assert dates(following) == expected


NO_SCHEDULE_RULES = [
    pytest.param(SameDay(), '2035-01-05', id='same day'),
    pytest.param(A_WEEK, '2035-01-12', id='a window'),
    pytest.param(NoDeadline(), None, id='no deadline'),
]


@pytest.mark.parametrize(('rule', 'due'), NO_SCHEDULE_RULES)
def test_with_no_schedule_the_schedule_date_is_the_day_the_instance_is_made(rule: DueRule, due: str | None):
    started = first_occurrence(NoSchedule(), rule, today=date(2035, 1, 5), timezone=LA)
    # 20:00 on the 5th for the household
    finished = datetime(2035, 1, 6, 4, tzinfo=UTC)
    following = next_occurrence(
        NoSchedule(), rule, finished=finished, previous_due=date(2035, 3, 1), previous_rule=rule, timezone=LA
    )

    assert [dates(started), dates(following)] == [('2035-01-05', due)] * 2


@pytest.mark.parametrize(
    ('schedule', 'following_date'),
    [
        (CalendarSchedule('FREQ=DAILY', date(2035, 1, 1), time(9)), '2035-01-05'),
        (AfterCompletionSchedule(CalendarDuration(days=1), time(9)), '2035-01-05'),
        (AfterCompletionSchedule(CalendarDuration(seconds=24 * 3600)), '2035-01-05'),
        (NoSchedule(), '2035-01-04'),
    ],
    ids=['calendar', 'after completion', 'after completion in hours', 'none'],
)
def test_no_deadline_keeps_the_schedule_date_and_gives_no_due_date(schedule: Schedule, following_date: str):
    finished = noon(2035, 1, 4)

    following = next_occurrence(
        schedule, NoDeadline(), finished=finished, previous_due=None, previous_rule=SameDay(), timezone=LA
    )
    first = first_occurrence(schedule, NoDeadline(), today=date(2035, 1, 5), timezone=LA)
    once = one_time_occurrence(schedule, NoDeadline(), today=date(2035, 1, 5), timezone=LA)

    assert dates(first) == dates(once) == ('2035-01-05', None)
    assert dates(following) == (following_date, None)


@pytest.mark.parametrize(
    'schedule',
    [
        CalendarSchedule('FREQ=DAILY', date(2027, 1, 1)),
        AfterCompletionSchedule(CalendarDuration(days=1)),
        AfterCompletionSchedule(CalendarDuration(seconds=3600)),
        NoSchedule(),
    ],
    ids=['calendar', 'after completion', 'after completion in hours', 'none'],
)
def test_a_window_past_the_year_9999_overflows(schedule: Schedule):
    with pytest.raises(OverflowError):
        next_occurrence(
            schedule, A_WEEK, finished=noon(9999, 12, 26), previous_due=None, previous_rule=SameDay(), timezone=LA
        )


def test_a_previous_due_date_with_no_day_for_the_household_overflows():
    # 05:00 on 1 January 10000 in Tokyo
    previous = datetime(9999, 12, 31, 20, tzinfo=UTC)

    with pytest.raises(OverflowError):
        next_occurrence(
            TENTH,
            A_WEEK,
            finished=noon(2035, 1, 5),
            previous_due=previous,
            previous_rule=A_WEEK,
            timezone=ZoneInfo('Asia/Tokyo'),
        )


def undated(pattern: str, weekend: WeekendRule = WeekendRule.KEEP) -> CalendarSchedule:
    return CalendarSchedule(pattern, None, weekend=weekend)


FOURTH_SATURDAY = undated('FREQ=WEEKLY;INTERVAL=4;BYDAY=SA', WeekendRule.AFTER)


@pytest.mark.parametrize(
    ('schedule', 'today', 'first', 'starts', 'following'),
    [
        (FOURTH_SATURDAY, date(2035, 1, 2), date(2035, 1, 8), date(2035, 1, 6), '2035-02-05'),
        (FOURTH_SATURDAY, date(2035, 1, 16), date(2035, 1, 22), date(2035, 1, 20), '2035-02-19'),
        (
            undated('FREQ=MONTHLY;INTERVAL=3;BYMONTHDAY=1', WeekendRule.BEFORE),
            date(2035, 8, 15),
            date(2035, 8, 31),
            date(2035, 9, 1),
            '2035-11-30',
        ),
        (
            undated('FREQ=MONTHLY', WeekendRule.AFTER),
            date(2035, 9, 15),
            date(2035, 9, 17),
            date(2035, 9, 15),
            '2035-10-15',
        ),
        (
            undated('FREQ=DAILY', WeekendRule.BEFORE),
            date(2035, 1, 6),
            date(2035, 1, 8),
            date(2035, 1, 8),
            '2035-01-09',
        ),
        (
            undated('FREQ=MONTHLY;BYMONTHDAY=31'),
            date(2035, 2, 10),
            date(2035, 2, 28),
            date(2035, 2, 28),
            '2035-03-31',
        ),
        (
            undated('FREQ=MONTHLY', WeekendRule.BEFORE),
            date(2035, 9, 15),
            date(2035, 9, 17),
            date(2035, 9, 17),
            '2035-10-17',
        ),
        (
            undated('FREQ=YEARLY', WeekendRule.BEFORE),
            date(2035, 9, 15),
            date(2035, 9, 17),
            date(2035, 9, 17),
            '2036-09-17',
        ),
        (
            undated('FREQ=WEEKLY;INTERVAL=4', WeekendRule.BEFORE),
            date(2035, 9, 15),
            date(2035, 9, 17),
            date(2035, 9, 17),
            '2035-10-15',
        ),
        (
            undated('FREQ=MONTHLY', WeekendRule.BEFORE),
            date(2035, 3, 31),
            date(2035, 4, 2),
            date(2035, 4, 2),
            '2035-05-02',
        ),
    ],
    ids=[
        'every fourth saturday',
        'every fourth saturday, later',
        'a quarter, moved before the first date',
        'the day of the month it is started on',
        'a weekend that would move to before today',
        'a short month',
        'a month, started on a weekend with before',
        'a year, started on a weekend with before',
        'every fourth week, started on a weekend with before',
        'a month, started on the last day of March with before',
    ],
)
def test_a_start_gives_the_first_date(
    schedule: CalendarSchedule, today: date, first: date, starts: date, following: str
):
    dated = replace(schedule, starts=starts)
    occurrence = first_occurrence(schedule, SameDay(), today=today, timezone=LA)
    finished = datetime.combine(first, time(12), LA)
    after = next_occurrence(
        dated, SameDay(), finished=finished, previous_due=first, previous_rule=SameDay(), timezone=LA
    )

    assert started(schedule, today) == dated
    assert dates(occurrence) == (first.isoformat(), first.isoformat())
    assert dates(after) == (following, following)


def test_a_follow_up_gives_the_first_date_from_the_households_day():
    schedule = undated('FREQ=WEEKLY;INTERVAL=4')
    # 20:00 on Monday the 1st for the household
    finished = datetime(2035, 1, 2, 4, tzinfo=UTC)

    following = next_occurrence(
        schedule, SameDay(), finished=finished, previous_due=None, previous_rule=SameDay(), timezone=LA
    )

    assert followed(schedule, date(2035, 1, 1)) == replace(schedule, starts=date(2035, 1, 1))
    assert dates(following) == ('2035-01-29', '2035-01-29')


def test_the_points_after_a_first_date_from_a_follow_up():
    dated = followed(FOURTH_SATURDAY, date(2035, 1, 2))

    first = next_occurrence(
        FOURTH_SATURDAY, SameDay(), finished=noon(2035, 1, 2), previous_due=None, previous_rule=SameDay(), timezone=LA
    )
    # postponed to the 15th, and done that day
    second = next_occurrence(
        dated,
        SameDay(),
        finished=noon(2035, 1, 15),
        previous_due=date(2035, 1, 15),
        previous_rule=SameDay(),
        timezone=LA,
    )
    third = next_occurrence(
        dated, SameDay(), finished=noon(2035, 2, 5), previous_due=date(2035, 2, 5), previous_rule=SameDay(), timezone=LA
    )

    assert dated == replace(FOURTH_SATURDAY, starts=date(2035, 1, 6))
    assert [dates(first)[0], dates(second)[0], dates(third)[0]] == ['2035-01-08', '2035-02-05', '2035-03-05']


@pytest.mark.parametrize(
    'schedule',
    [TUESDAYS, AfterCompletionSchedule(CalendarDuration(days=1)), NoSchedule()],
    ids=['with a first date', 'after completion', 'none'],
)
def test_a_schedule_that_takes_no_first_date_is_left_as_it_is(schedule: Schedule):
    assert started(schedule, date(2035, 1, 1)) == schedule
    assert followed(schedule, date(2035, 1, 1)) == schedule


@pytest.mark.parametrize(
    'day', [date(2200, 1, 1), date(9999, 12, 31)], ids=['past the supported years', 'no date left']
)
def test_a_first_date_that_cannot_be_used_is_unwritable(day: date):
    # the 31st of December 9999 is a Friday
    with pytest.raises(UnwritableTask):
        followed(undated('FREQ=WEEKLY;BYDAY=TU'), day)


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
        (Months(1200), time(8)),
    ],
)
def test_an_after_completion_schedule_that_gives_due_dates(interval: CalendarDuration | Months, at: time | None):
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


def held(due: DueDate | None, start: DueDate | None = None) -> Task:
    return Task('chores', 'bin', '"1"', 'Bins', due=due, start=start)


@pytest.mark.parametrize(
    ('old', 'new'),
    [
        pytest.param(TUESDAY, date(2027, 1, 8), id='a later day'),
        pytest.param(TUESDAY, date(2027, 1, 2), id='an earlier day'),
        pytest.param(TUESDAY, noon(2027, 1, 5), id='a time for a day'),
        pytest.param(noon(2027, 1, 5), noon(2027, 1, 8), id='a time for a time'),
        pytest.param(None, TUESDAY, id='a task with no due date'),
    ],
)
def test_postponing_replaces_the_due_date_and_nothing_else(old: DueDate | None, new: DueDate):
    task = replace(
        held(old),
        description='Both',
        priority=1,
        categories=('outside',),
        alarm=None if old is None else Alarm(CalendarDuration()),
        template_id='bins',
        prev_uid='last',
        assignee='a',
    )

    assert postponed(task, new, LA) == replace(task, due=new)


@pytest.mark.parametrize(
    ('old', 'day', 'expected'),
    [
        pytest.param(
            datetime(2035, 1, 10, 9, tzinfo=LA), date(2035, 1, 15), datetime(2035, 1, 15, 9, tzinfo=LA), id='later'
        ),
        pytest.param(
            datetime(2035, 1, 10, 9, 20, 30, tzinfo=LA),
            date(2035, 1, 2),
            datetime(2035, 1, 2, 9, 20, 30, tzinfo=LA),
            id='earlier, with seconds',
        ),
        pytest.param(
            datetime(2035, 3, 10, 9, tzinfo=LA),
            date(2035, 3, 12),
            datetime(2035, 3, 12, 9, tzinfo=LA),
            id='clocks forward',
        ),
        pytest.param(
            datetime(2035, 11, 3, 9, tzinfo=LA),
            date(2035, 11, 5),
            datetime(2035, 11, 5, 9, tzinfo=LA),
            id='clocks back',
        ),
        pytest.param(
            datetime(2035, 3, 10, 17, tzinfo=UTC),
            date(2035, 3, 12),
            datetime(2035, 3, 12, 16, tzinfo=UTC),
            id='held in UTC, clocks forward',
        ),
        pytest.param(
            datetime(2035, 11, 3, 17, tzinfo=ZoneInfo('Europe/Berlin')),
            date(2035, 11, 5),
            datetime(2035, 11, 5, 18, tzinfo=ZoneInfo('Europe/Berlin')),
            id='held in another zone, clocks back',
        ),
        pytest.param(
            datetime(2035, 1, 11, 5, tzinfo=UTC),
            date(2035, 1, 15),
            datetime(2035, 1, 16, 5, tzinfo=UTC),
            id="the household's day",
        ),
        pytest.param(
            datetime(2035, 3, 10, 2, 30, tzinfo=LA),
            date(2035, 3, 11),
            datetime(2035, 3, 11, 3, 30, tzinfo=LA),
            id='a skipped time',
        ),
    ],
)
def test_postponing_a_time_to_a_day_keeps_the_time_of_day(old: datetime, day: date, expected: datetime):
    moved = postponed(held(old), day, LA).due

    assert shown(moved) == expected.isoformat()
    assert isinstance(moved, datetime)
    assert moved.tzinfo == expected.tzinfo


def test_postponing_to_a_day_a_time_with_no_household_day_takes_the_day():
    moved = postponed(held(datetime(1, 1, 1, tzinfo=UTC)), date(2027, 1, 12), LA).due

    assert shown(moved) == '2027-01-12'


@pytest.mark.parametrize('status', [TaskStatus.COMPLETED, TaskStatus.CANCELLED])
@pytest.mark.parametrize(
    'due',
    [TUESDAY, date(2027, 1, 8), datetime(1, 1, 1, tzinfo=timezone(timedelta(hours=5)))],
    ids=['the same', 'another', 'unwritable'],
)
def test_only_an_open_task_is_postponed(status: TaskStatus, due: DueDate):
    with pytest.raises(WrongStatus):
        _ = postponed(replace(held(TUESDAY), status=status), due, LA)


@pytest.mark.parametrize(
    ('task', 'due'),
    [
        pytest.param(held(TUESDAY), TUESDAY, id='a day'),
        pytest.param(held(noon(2027, 1, 5)), datetime(2027, 1, 5, 20, tzinfo=UTC), id='another offset'),
        pytest.param(held(noon(2027, 1, 5)), TUESDAY, id='the day of a time'),
        pytest.param(held(TUESDAY, date(2027, 1, 8)), TUESDAY, id='a day, the start after it'),
        pytest.param(
            held(noon(2027, 1, 5), noon(2027, 1, 8)),
            datetime(2027, 1, 5, 20, tzinfo=UTC),
            id='a time, the start after it',
        ),
    ],
)
def test_postponing_to_the_same_due_date_changes_nothing(task: Task, due: DueDate):
    assert postponed(task, due, LA) == task


def test_the_other_pass_of_a_repeated_hour_is_another_due_date():
    first = datetime(2026, 11, 1, 1, 30, tzinfo=LA)

    assert shown(postponed(held(first), first.replace(fold=1), LA).due) == '2026-11-01T01:30:00-08:00'


@pytest.mark.parametrize(
    ('old', 'start', 'new', 'expected'),
    [
        pytest.param(TUESDAY, None, date(2027, 1, 12), None, id='no start'),
        pytest.param(TUESDAY, TUESDAY, date(2027, 1, 12), '2027-01-12', id='the due day, later'),
        pytest.param(TUESDAY, TUESDAY, date(2027, 1, 1), '2027-01-01', id='the due day, earlier'),
        pytest.param(TUESDAY, date(2027, 1, 3), date(2027, 1, 12), '2027-01-10', id='days before, later'),
        pytest.param(TUESDAY, date(2027, 1, 3), date(2027, 1, 1), '2026-12-30', id='days before, earlier'),
        pytest.param(
            noon(2027, 1, 5), noon(2027, 1, 5), noon(2027, 1, 12), '2027-01-12T12:00:00-08:00', id='the due time'
        ),
        pytest.param(
            noon(2027, 1, 5),
            datetime(2027, 1, 5, 9, tzinfo=LA),
            noon(2027, 1, 12),
            '2027-01-12T09:00:00-08:00',
            id='hours before',
        ),
        pytest.param(
            noon(2027, 1, 5),
            datetime(2027, 1, 5, 11, tzinfo=LA),
            datetime(2027, 1, 12, 10, tzinfo=LA),
            '2027-01-12T10:00:00-08:00',
            id='moved past the new due time',
        ),
        pytest.param(TUESDAY, TUESDAY, noon(2027, 1, 12), '2027-01-12T12:00:00-08:00', id='a day beside a time'),
        pytest.param(
            noon(2027, 1, 5),
            noon(2027, 1, 5),
            date(2027, 1, 12),
            '2027-01-12T12:00:00-08:00',
            id='a day for the due time',
        ),
        pytest.param(
            noon(2027, 1, 5),
            datetime(2027, 1, 3, 9, tzinfo=LA),
            date(2027, 1, 12),
            '2027-01-10T09:00:00-08:00',
            id='a day for a time, a start days before',
        ),
        # moved on by the gap, the start would be after the due time
        pytest.param(
            datetime(2027, 1, 5, 3, 10, tzinfo=LA),
            datetime(2027, 1, 5, 2, 45, tzinfo=LA),
            date(2027, 3, 14),
            '2027-03-14T03:10:00-07:00',
            id='a day for a time, a start that no longer fits',
        ),
        pytest.param(None, date(2027, 1, 3), TUESDAY, '2027-01-03', id='no old due date, a start that fits'),
        pytest.param(None, date(2027, 1, 8), TUESDAY, '2027-01-05', id='no old due date, a start after'),
        pytest.param(None, noon(2027, 1, 3), TUESDAY, '2027-01-05', id='no old due date, a start of the other kind'),
        pytest.param(
            noon(2027, 1, 5),
            datetime(2027, 1, 5, 9, tzinfo=LA),
            datetime(2027, 1, 5, 10, tzinfo=LA),
            '2027-01-05T09:00:00-08:00',
            id='the same day, a start before',
        ),
        pytest.param(
            noon(2027, 1, 5),
            datetime(2027, 1, 5, 9, tzinfo=LA),
            datetime(2027, 1, 5, 9, tzinfo=LA),
            '2027-01-05T09:00:00-08:00',
            id='the same day, a start at the new time',
        ),
        pytest.param(
            noon(2027, 1, 5),
            datetime(2027, 1, 5, 9, tzinfo=LA),
            datetime(2027, 1, 5, 8, tzinfo=LA),
            '2027-01-05T08:00:00-08:00',
            id='the same day, a start after',
        ),
        # the old due date is 4 January in the household
        pytest.param(
            datetime(2027, 1, 5, 2, tzinfo=UTC),
            noon(2027, 1, 3),
            noon(2027, 1, 6),
            '2027-01-05T12:00:00-08:00',
            id="the household's days",
        ),
    ],
)
def test_the_start_of_a_postponed_task(old: DueDate | None, start: DueDate | None, new: DueDate, expected: str | None):
    task = held(old, start)

    moved = postponed(task, new, LA)

    assert shown(moved.start) == expected
    # and the codec can write it
    original = codec.create(task, now=noon(2027, 1, 1), timezone=LA)
    written = codec.update(original, moved, now=noon(2027, 1, 1), timezone=LA)
    read = codec.decode(written, list_id=task.list_id, etag=task.etag, timezone=LA)
    assert (read.due, read.start) == (moved.due, moved.start)


@pytest.mark.parametrize('zone', [LA, ZoneInfo('UTC')], ids=str)
@pytest.mark.parametrize(
    ('old', 'new'),
    [(date(2027, 3, 12), date(2027, 3, 15)), (date(2027, 11, 5), date(2027, 11, 8))],
    ids=['clocks forward', 'clocks back'],
)
def test_a_start_keeps_its_time_of_day_and_zone_across_a_clock_change(old: date, new: date, zone: ZoneInfo):
    nine = datetime.combine(old, time(9), LA).astimezone(zone)

    moved = postponed(held(nine, nine), datetime.combine(new, time(9), LA), LA)

    assert moved.start == datetime.combine(new, time(9), LA)
    assert isinstance(moved.start, datetime)
    assert moved.start.tzinfo == zone


@pytest.mark.parametrize('old', [TUESDAY, noon(2027, 1, 5)], ids=['held on a day', 'held at a time'])
@pytest.mark.parametrize(
    'due',
    [
        datetime(1, 1, 1, tzinfo=timezone(timedelta(hours=5))),
        datetime(9999, 12, 31, 23, 30, tzinfo=timezone(timedelta(hours=-5))),
    ],
    ids=['before the first year', 'after the last year'],
)
def test_a_due_date_that_cannot_be_written_is_refused(old: DueDate, due: DueDate):
    with pytest.raises(UnwritableTask, match=f'years that can be written: {re.escape(str(due))}'):
        _ = postponed(held(old), due, LA)


@pytest.mark.parametrize(
    ('old', 'day', 'zone'),
    [
        (TUESDAY, date(1, 1, 1), ZoneInfo('Europe/Berlin')),
        (datetime(2027, 1, 5, 0, 30, tzinfo=ZoneInfo('Europe/Berlin')), date(1, 1, 1), ZoneInfo('Europe/Berlin')),
        (datetime(2027, 1, 5, 23, tzinfo=LA), date(9999, 12, 31), LA),
    ],
    ids=['a first day', 'a time on the first day', 'a time on the last day'],
)
def test_a_day_that_cannot_be_written_is_refused(old: DueDate, day: date, zone: ZoneInfo):
    with pytest.raises(UnwritableTask, match=f'years that can be written: {day}$'):
        _ = postponed(held(old), day, zone)


def test_a_start_that_would_leave_the_calendar_becomes_the_due_date():
    task = held(TUESDAY, date(1, 1, 2))

    assert postponed(task, date(2026, 1, 5), LA).start == date(2026, 1, 5)


def previewed(schedule: Schedule, rule: DueRule, day: date) -> list[tuple[str, str | None]]:
    return [dates(occurrence) for occurrence in preview(schedule, rule, day=day, timezone=LA)]


@pytest.mark.parametrize(
    ('schedule', 'rule', 'day', 'expected'),
    [
        (
            CalendarSchedule('FREQ=MONTHLY;BYMONTHDAY=31', date(2035, 1, 1), weekend=WeekendRule.BEFORE),
            A_WEEK,
            date(2035, 1, 1),
            [
                ('2035-01-31', '2035-02-07'),
                ('2035-02-28', '2035-03-07'),
                ('2035-03-30', '2035-04-06'),
                ('2035-04-30', '2035-05-07'),
                ('2035-05-31', '2035-06-07'),
            ],
        ),
        (
            FOURTH_SATURDAY,
            SameDay(),
            date(2035, 1, 2),
            [(day, day) for day in ('2035-01-08', '2035-02-05', '2035-03-05', '2035-04-02', '2035-04-30')],
        ),
        (
            AfterCompletionSchedule(Months(1)),
            SameDay(),
            date(2035, 1, 31),
            [(day, day) for day in ('2035-01-31', '2035-02-28', '2035-03-28', '2035-04-28', '2035-05-28')],
        ),
        (
            AfterCompletionSchedule(CalendarDuration(days=4), time(9)),
            A_WEEK,
            date(2035, 3, 3),
            [
                ('2035-03-03', '2035-03-10T09:00:00-08:00'),
                ('2035-03-07', '2035-03-14T09:00:00-07:00'),
                ('2035-03-11', '2035-03-18T09:00:00-07:00'),
                ('2035-03-15', '2035-03-22T09:00:00-07:00'),
                ('2035-03-19', '2035-03-26T09:00:00-07:00'),
            ],
        ),
        (
            AfterCompletionSchedule(CalendarDuration(seconds=4 * 3600)),
            SameDay(),
            date(2035, 1, 1),
            [
                ('2035-01-01', '2035-01-01'),
                *(('2035-01-01', f'2035-01-01T{hour:02}:00:00-08:00') for hour in (4, 8, 12, 16)),
            ],
        ),
        (
            AfterCompletionSchedule(CalendarDuration(seconds=4 * 3600)),
            NoDeadline(),
            date(2035, 1, 1),
            [('2035-01-01', None)] * 5,
        ),
        (NoSchedule(), A_WEEK, date(2035, 1, 5), [('2035-01-05', '2035-01-12')]),
    ],
    ids=[
        'the 31st, moved before a weekend',
        'every fourth saturday with no first date',
        'a month after completion',
        'days after completion at a time, across a clock change',
        'hours after completion',
        'hours after completion with no deadline',
        'no schedule',
    ],
)
def test_a_preview(schedule: Schedule, rule: DueRule, day: date, expected: list[tuple[str, str | None]]):
    assert previewed(schedule, rule, day) == expected


@pytest.mark.parametrize(
    'schedule',
    [
        TENTH,
        CalendarSchedule('FREQ=DAILY', date(2035, 1, 1), time(9)),
        AfterCompletionSchedule(CalendarDuration(days=4)),
        AfterCompletionSchedule(Months(1), time(9)),
        AfterCompletionSchedule(CalendarDuration(seconds=30 * 3600)),
        NoSchedule(),
    ],
    ids=['calendar', 'calendar at a time', 'after days', 'after months', 'after hours', 'none'],
)
def test_a_preview_with_no_deadline_gives_the_same_schedule_dates(schedule: Schedule):
    day = date(2035, 1, 5)

    with_deadline = previewed(schedule, SameDay(), day)

    assert previewed(schedule, NoDeadline(), day) == [(schedule_date, None) for schedule_date, _ in with_deadline]


@pytest.mark.parametrize(
    'schedule',
    [FOURTH_SATURDAY, CalendarSchedule('FREQ=WEEKLY;BYDAY=TU', date(2035, 6, 1))],
    ids=['no first date', 'a first date to come'],
)
def test_a_preview_begins_with_the_occurrence_of_a_start(schedule: CalendarSchedule):
    day = date(2035, 1, 2)

    first = preview(schedule, A_WEEK, day=day, timezone=LA)[0]

    assert first == first_occurrence(schedule, A_WEEK, today=day, timezone=LA)


@pytest.mark.parametrize(
    ('schedule', 'rule', 'day', 'expected'),
    [
        (
            AfterCompletionSchedule(CalendarDuration(days=1)),
            SameDay(),
            date(9999, 12, 28),
            [(day, day) for day in ('9999-12-28', '9999-12-29', '9999-12-30', '9999-12-31')],
        ),
        (
            AfterCompletionSchedule(CalendarDuration(days=1)),
            DueWindow(CalendarDuration(days=2)),
            date(9999, 12, 28),
            [('9999-12-28', '9999-12-30'), ('9999-12-29', '9999-12-31')],
        ),
        (
            CalendarSchedule('FREQ=YEARLY;INTERVAL=300', date(2000, 1, 1)),
            SameDay(),
            date(9000, 1, 1),
            [(day, day) for day in ('9200-01-01', '9500-01-01', '9800-01-01')],
        ),
    ],
    ids=['no schedule date left', 'no due date left', 'no point left'],
)
def test_a_preview_ends_before_the_year_10000(
    schedule: Schedule, rule: DueRule, day: date, expected: list[tuple[str, str | None]]
):
    assert previewed(schedule, rule, day) == expected
