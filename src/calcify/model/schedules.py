"""When instances are due (design doc sections 5.4 and 6.4). A "day" is a day in the household's timezone."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from datetime import time as TimeOfDay
from zoneinfo import ZoneInfo

from calcify.model.duration import CalendarDuration
from calcify.model.pattern import first_point
from calcify.model.ports import UnwritableTask, WrongStatus
from calcify.model.tasks import DueDate, Task
from calcify.model.templates import AfterCompletionSchedule, CalendarSchedule, NoSchedule, Schedule

_UTC_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def next_due(
    schedule: Schedule, *, completed: datetime, previous_due: DueDate | None, timezone: ZoneInfo
) -> DueDate | None:
    """The due date of the instance that follows one completed at ``completed``.

    ``previous_due`` is the completed instance's due date if it is an instance of the same template, else ``None``.

    Raises ``OverflowError`` if the due date can't be expressed before the year 10000.
    """
    match schedule:
        case CalendarSchedule():
            # after the previous due day too, so that doing a chore early does not repeat it
            latest = _day(completed, timezone)
            if previous_due is not None:
                latest = max(latest, _day(previous_due, timezone))
            point = first_point(schedule.pattern, schedule.starts, latest, inclusive=False)
            return None if point is None else _at(point, schedule.time, timezone)
        case AfterCompletionSchedule():
            due = offset_due(schedule.interval, completed=completed, timezone=timezone)
            # only whole days take a time of day, and they give a day
            return due if schedule.time is None else _at(due, schedule.time, timezone)
        case NoSchedule():
            return None


def first_due(schedule: Schedule, *, today: date, timezone: ZoneInfo) -> DueDate | None:
    """The due date of an instance with no predecessor.

    Raises ``OverflowError`` if the due date can't be expressed before the year 10000.
    """
    match schedule:
        case CalendarSchedule():
            point = first_point(schedule.pattern, schedule.starts, today, inclusive=True)
            return None if point is None else _at(point, schedule.time, timezone)
        case AfterCompletionSchedule():
            return _at(today, schedule.time, timezone)
        case NoSchedule():
            return None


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

    Raises ``WrongStatus`` if the task is not open, and ``UnwritableTask`` if ``due`` can't be written.
    """
    if not task.is_open:
        raise WrongStatus(f'task {task.uid!r} is not open')
    # left as it is, even beside a start that could not be written
    if task.due is not None and _is_same_due(task.due, due):
        return task
    try:
        _ = _in_utc(due, timezone).astimezone(timezone)
    except OverflowError as error:
        raise UnwritableTask(f'a due date outside the years that can be written: {due}') from error
    start = None if task.start is None else _moved_start(task.start, task.due, due, timezone)
    return replace(task, due=due, start=start)


def _is_same_due(held: DueDate, due: DueDate) -> bool:
    """Whether the two are one day, or one instant, also for a time with no UTC form."""
    if isinstance(held, datetime) and isinstance(due, datetime):
        # unlike `==` in one zone, this tells the two passes of a repeated hour apart
        return held - _UTC_EPOCH == due - _UTC_EPOCH
    return held == due


def _moved_start(start: DueDate, old_due: DueDate | None, due: DueDate, timezone: ZoneInfo) -> DueDate:
    """``start`` moved by the days from ``old_due`` to ``due``, or ``due`` if that does not fit beside it."""
    try:
        days = 0 if old_due is None else (_day(due, timezone) - _day(old_due, timezone)).days
        moved = _days_later(start, days, timezone)
        # what the codec accepts
        fits = isinstance(moved, datetime) == isinstance(due, datetime) and _in_utc(moved, timezone) <= _in_utc(
            due, timezone
        )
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


def _in_utc(moment: DueDate, timezone: ZoneInfo) -> datetime:
    """``moment`` in UTC, a day meaning its midnight in ``timezone``. Raises ``OverflowError`` if it has no UTC form."""
    local = moment if isinstance(moment, datetime) else datetime.combine(moment, TimeOfDay(), timezone)
    return local.astimezone(UTC)


def _day(moment: DueDate, timezone: ZoneInfo) -> date:
    return moment.astimezone(timezone).date() if isinstance(moment, datetime) else moment


def _at(day: date, time: TimeOfDay | None, timezone: ZoneInfo) -> DueDate:
    """``day``, at ``time`` if there is one. A skipped time moves on by the gap, and a repeated one is the first."""
    if time is None:
        return day
    # through UTC, as a skipped time is not yet one the clock shows
    return datetime.combine(day, time, timezone).astimezone(UTC).astimezone(timezone)
