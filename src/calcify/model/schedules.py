"""When instances are due (design doc section 5.4). A "day" is a day in the household's timezone."""

from datetime import UTC, date, datetime, timedelta
from datetime import time as TimeOfDay
from zoneinfo import ZoneInfo

from calcify.model.duration import CalendarDuration
from calcify.model.pattern import first_point
from calcify.model.tasks import DueDate
from calcify.model.templates import AfterCompletionSchedule, CalendarSchedule, NoSchedule, Schedule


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


def _day(moment: DueDate, timezone: ZoneInfo) -> date:
    return moment.astimezone(timezone).date() if isinstance(moment, datetime) else moment


def _at(day: date, time: TimeOfDay | None, timezone: ZoneInfo) -> DueDate:
    """``day``, at ``time`` if there is one. A skipped time moves on by the gap, and a repeated one is the first."""
    if time is None:
        return day
    # through UTC, as a skipped time is not yet one the clock shows
    return datetime.combine(day, time, timezone).astimezone(UTC).astimezone(timezone)
