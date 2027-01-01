"""When instances are due (design doc sections 5.4 and 6.4). A "day" is a day in the household's timezone."""

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta, tzinfo
from datetime import time as TimeOfDay
from functools import partial
from zoneinfo import ZoneInfo

from calcify.model.duration import CalendarDuration, Months
from calcify.model.pattern import WeekendRule, first_allowed, first_point
from calcify.model.ports import UnwritableTask, WrongStatus
from calcify.model.tasks import UTC_EPOCH, DueDate, Task, at_midnight, start_refusal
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
)


@dataclass(frozen=True, slots=True)
class DueTime:
    """The time of day of a due date."""

    clock: TimeOfDay
    """On the household's clock."""
    zone: tzinfo
    """What the due date is written in."""


@dataclass(frozen=True, slots=True)
class Occurrence:
    """An instance's schedule date, and its due date by the due rule."""

    schedule_date: date
    due: DueDate | None
    """``None`` with no deadline."""
    time: DueTime | None
    """Kept beside the date, which may skip it. ``None`` for a whole day."""


def due_of(occurrence: Occurrence | None) -> DueDate | None:
    """The due date, or ``None`` if there is no occurrence or it has no deadline."""
    return None if occurrence is None else occurrence.due


def started(schedule: Schedule, today: date) -> Schedule:
    """``schedule``, a calendar without a first date given the one that a start ``today`` gives it.

    Raises ``UnwritableTask`` if the pattern can't be used from that date.
    """
    match schedule:
        case CalendarSchedule():
            return _dated(schedule, today, schedule.weekend)[0]
        case AfterCompletionSchedule() | NoSchedule():
            return schedule


def followed(schedule: Schedule, day: date) -> Schedule:
    """As ``started``, for an instance that follows one finished on ``day``."""
    match schedule:
        case CalendarSchedule():
            return _dated(schedule, day, WeekendRule.KEEP)[0]
        case AfterCompletionSchedule() | NoSchedule():
            return schedule


def next_occurrence(
    schedule: Schedule,
    rule: DueRule,
    *,
    finished: datetime,
    previous_due: DueDate | None,
    previous_rule: DueRule,
    timezone: ZoneInfo,
) -> Occurrence | None:
    """The occurrence that follows an instance finished at ``finished``.

    ``previous_due`` is the finished instance's due date if it is an instance of the same template, else ``None``,
    and ``previous_rule`` the due rule that it was made by.

    A calendar without a first date counts from the one ``followed`` gives it for the day finished.

    ``None`` if a calendar pattern has no point left before the year 10000. Raises ``OverflowError`` if a date can't
    be expressed before then, and ``UnwritableTask`` as ``followed`` does.
    """
    match schedule:
        case CalendarSchedule():
            # after the previous schedule date too, so that doing a chore early does not repeat it
            latest = _day(finished, timezone)
            _, starts = _dated(schedule, latest, WeekendRule.KEEP)
            previous = None if previous_due is None else _schedule_date(previous_due, previous_rule, timezone)
            if previous is not None:
                latest = max(latest, previous)
            point = first_point(schedule.pattern, starts, latest, weekend=schedule.weekend, inclusive=False)
            return None if point is None else _occurrence(point, _due_time(schedule.time, timezone), rule, timezone)
        case AfterCompletionSchedule():
            if isinstance(schedule.interval, Months):
                reached = schedule.interval.after(_day(finished, timezone))
            else:
                reached = offset_due(schedule.interval, completed=finished, timezone=timezone)
            # an interval that is not whole days gives a time, and takes no time of day
            if isinstance(reached, datetime):
                return _occurrence(reached.date(), DueTime(reached.time(), timezone), rule, timezone)
            return _occurrence(reached, _due_time(schedule.time, timezone), rule, timezone)
        case NoSchedule():
            return _occurrence(_day(finished, timezone), None, rule, timezone)


def first_occurrence(schedule: Schedule, rule: DueRule, *, today: date, timezone: ZoneInfo) -> Occurrence | None:
    """The occurrence of an instance with no predecessor.

    A calendar without a first date counts from the one ``started`` gives it.

    ``None`` and ``OverflowError`` as for ``next_occurrence``, and ``UnwritableTask`` as for ``started``.
    """
    match schedule:
        case CalendarSchedule():
            _, starts = _dated(schedule, today, schedule.weekend)
            point = first_point(schedule.pattern, starts, today, weekend=schedule.weekend, inclusive=True)
            return None if point is None else _occurrence(point, _due_time(schedule.time, timezone), rule, timezone)
        case AfterCompletionSchedule() | NoSchedule():
            return one_time_occurrence(schedule, rule, today=today, timezone=timezone)


def one_time_occurrence(schedule: Schedule, rule: DueRule, *, today: date, timezone: ZoneInfo) -> Occurrence:
    """The occurrence of a one-time instance made ``today``: that day, whatever the pattern of a calendar.

    Raises ``OverflowError`` as ``next_occurrence`` does.
    """
    match schedule:
        case CalendarSchedule() | AfterCompletionSchedule():
            return _occurrence(today, _due_time(schedule.time, timezone), rule, timezone)
        case NoSchedule():
            return _occurrence(today, None, rule, timezone)


def occurrence_due_on(due: DueDate, rule: DueRule, timezone: ZoneInfo) -> Occurrence | None:
    """The occurrence of an instance due on ``due`` by ``rule``, its time of day that of ``due``.

    ``None`` if the rule gives no schedule date. Raises ``OverflowError`` if ``due`` has no day in ``timezone``.
    """
    schedule_date = _schedule_date(due, rule, timezone)
    if schedule_date is None:
        return None
    time = None
    if isinstance(due, datetime):
        time = DueTime(due.astimezone(timezone).time(), due.tzinfo or timezone)
    return Occurrence(schedule_date, due, time)


def with_rule(occurrence: Occurrence, rule: DueRule, timezone: ZoneInfo) -> Occurrence:
    """``occurrence``, due by ``rule``. Raises ``OverflowError`` if that passes the year 9999."""
    return _occurrence(occurrence.schedule_date, occurrence.time, rule, timezone)


def preview(schedule: Schedule, rule: DueRule, *, day: date, timezone: ZoneInfo) -> list[Occurrence]:
    """The first 5 occurrences of a chore started on ``day``, each instance finished at the moment it was for.

    No schedule gives one. There are fewer than 5 if the pattern has no point left, or a date passes the year 9999.

    Raises ``UnwritableTask`` as ``started`` does.
    """
    # dated once, or each step would count `INTERVAL` from a new first date
    schedule = started(schedule, day)
    step = partial(first_occurrence, schedule, today=day, timezone=timezone)
    occurrences: list[Occurrence] = []
    try:
        for _ in range(1 if isinstance(schedule, NoSchedule) else 5):
            # asked twice: due the same day, an instance is due at the moment it is for, whatever `rule` is.
            # The second search is the price of holding no date rule here.
            occurrence, moment = step(rule), due_of(step(SameDay()))
            if occurrence is None or moment is None:
                break
            occurrences.append(occurrence)
            finished = at_midnight(moment, timezone)
            step = partial(
                next_occurrence, schedule, finished=finished, previous_due=None, previous_rule=rule, timezone=timezone
            )
    except OverflowError:
        pass
    return occurrences


def offset_due(offset: CalendarDuration, *, completed: datetime, timezone: ZoneInfo) -> DueDate:
    """``offset`` after ``completed``: a day if it is whole days, else a time.

    Raises ``OverflowError`` if that passes the year 9999.
    """
    local = completed.astimezone(timezone)
    if not offset.seconds:
        return local.date() + timedelta(days=offset.days)
    return offset.after(local).astimezone(timezone).replace(microsecond=0)


def postponed(task: Task, due: DueDate, timezone: ZoneInfo) -> Task:
    """``task`` moved to ``due``, its start moved along. Nothing else changes.

    A day given for a task due at a time moves it to that day, at its own time of day.

    Raises ``WrongStatus`` if the task is not open, and ``UnwritableTask`` if the new due date can't be written.
    """
    if not task.is_open:
        raise WrongStatus(f'task {task.uid!r} is not open')
    try:
        new_due = _postponed_due(task.due, due, timezone)
        # left as it is, even beside a start that could not be written
        if task.due is not None and _is_same_due(task.due, new_due):
            return task
        _ = at_midnight(new_due, timezone).astimezone(UTC).astimezone(timezone)
    except OverflowError as error:
        raise UnwritableTask(f'a due date outside the years that can be written: {due}') from error
    start = None if task.start is None else _moved_start(task.start, task.due, new_due, timezone)
    return replace(task, due=new_due, start=start)


def _postponed_due(held: DueDate | None, due: DueDate, timezone: ZoneInfo) -> DueDate:
    """``due``, or if it is a day and ``held`` a time, ``held`` moved to that day."""
    if not isinstance(held, datetime) or isinstance(due, datetime):
        return due
    try:
        held_day = _day(held, timezone)
    except OverflowError:  # no day in the household's timezone, so no time of day to keep
        return due
    return _days_later(held, (due - held_day).days, timezone)


def _is_same_due(held: DueDate, due: DueDate) -> bool:
    """Whether the two are one day, or one instant, also for a time with no UTC form."""
    if isinstance(held, datetime) and isinstance(due, datetime):
        # unlike `==` in one zone, this tells the two passes of a repeated hour apart
        return held - UTC_EPOCH == due - UTC_EPOCH
    return held == due


def _moved_start(start: DueDate, old_due: DueDate | None, due: DueDate, timezone: ZoneInfo) -> DueDate:
    """``start`` moved by the days from ``old_due`` to ``due``, or ``due`` if that does not fit beside it."""
    try:
        days = 0 if old_due is None else (_day(due, timezone) - _day(old_due, timezone)).days
        moved = _days_later(start, days, timezone)
        fits = start_refusal(moved, due, timezone) is None
    except OverflowError:  # a date left the calendar on the way, the held due date included, so it does not fit
        return due
    return moved if fits else due


def _days_later(moment: DueDate, days: int, timezone: ZoneInfo) -> DueDate:
    """``days`` later on the household's calendar. A time stays in its own zone."""
    if not days:
        return moment
    if not isinstance(moment, datetime):
        return moment + timedelta(days=days)
    return CalendarDuration(days=days).after(moment.astimezone(timezone)).astimezone(moment.tzinfo)


def _dated(schedule: CalendarSchedule, day: date, weekend: WeekendRule) -> tuple[CalendarSchedule, date]:
    """``schedule`` with a first date, and that date.

    One without takes the first day from ``day`` on that its pattern allows and ``weekend`` does not move to before.
    """
    if schedule.starts is not None:
        return schedule, schedule.starts
    starts = first_allowed(schedule.pattern, day, weekend=weekend)
    if starts is None:
        raise UnwritableTask(f'the pattern has no date from {day} on: {schedule.pattern!r}')
    try:
        return replace(schedule, starts=starts), starts
    except InvalidSchedule as error:
        raise UnwritableTask(str(error)) from error


def _window(rule: DueRule) -> int | None:
    """The days from the schedule date to the due date, or ``None`` with no deadline."""
    match rule:
        case SameDay():
            return 0
        case DueWindow(length):
            return length.days
        case NoDeadline():
            return None


def _occurrence(schedule_date: date, time: DueTime | None, rule: DueRule, timezone: ZoneInfo) -> Occurrence:
    window = _window(rule)
    due = None if window is None else _at(schedule_date + timedelta(days=window), time, timezone)
    return Occurrence(schedule_date, due, time)


def _schedule_date(due: DueDate, rule: DueRule, timezone: ZoneInfo) -> date | None:
    """The schedule date of an instance due on ``due`` by ``rule``. ``None`` if the rule gives none."""
    window = _window(rule)
    if window is None:
        return None
    due_day = _day(due, timezone)
    try:
        return due_day - timedelta(days=window)
    except OverflowError:  # before the year 1
        return None


def _day(moment: DueDate, timezone: ZoneInfo) -> date:
    return moment.astimezone(timezone).date() if isinstance(moment, datetime) else moment


def _due_time(clock: TimeOfDay | None, timezone: ZoneInfo) -> DueTime | None:
    return None if clock is None else DueTime(clock, timezone)


def _at(day: date, time: DueTime | None, timezone: ZoneInfo) -> DueDate:
    """``day``, at ``time`` if there is one.

    A skipped time moves on by the gap. A repeated one is the first, unless its ``fold`` says the second.
    """
    if time is None:
        return day
    # through UTC, as a skipped time is not yet one the clock shows
    return datetime.combine(day, time.clock, timezone).astimezone(UTC).astimezone(time.zone)
