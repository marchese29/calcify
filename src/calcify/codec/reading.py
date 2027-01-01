"""Reading a VTODO as a task."""

from collections.abc import Container, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, override
from zoneinfo import ZoneInfo

from icalendar import Alarm as VAlarm
from icalendar import Component, Timezone, TimezoneDaylight, TimezoneStandard, Todo, vUnknown
from icalendar.cal.component_factory import ComponentFactory
from icalendar.parser import Contentline, Parameters
from icalendar.parser.ical.component import ComponentIcalParser
from icalendar.prop import VPROPERTY

from calcify.codec.times import in_zoneinfo, read_time
from calcify.model.duration import CalendarDuration
from calcify.model.tasks import Alarm, DueDate, ETag, ListId, Task, TaskState, TaskStatus, at_midnight

_AS_WRITTEN = {
    'VTODO': (
        'DUE',
        'DTSTART',
        'DURATION',
        'COMPLETED',
        'X-CALCIFY-TEMPLATE',
        'X-CALCIFY-PREV',
        'X-CALCIFY-ASSIGNEE',
        'X-CALCIFY-STATE',
        'X-CALCIFY-ONE-TIME',
        'CREATED',
        'LAST-MODIFIED',
        'DTSTAMP',
    ),
    'VALARM': ('TRIGGER',),
}


class UnreadableTask(ValueError):
    """The text holds no VTODO that can be read as a task."""


class NoTask(UnreadableTask):
    """The text is a VCALENDAR that holds no VTODO: an event, say."""


@dataclass(frozen=True, slots=True)
class Trigger:
    """When a ``VALARM`` that notifies goes off."""

    at: CalendarDuration | datetime
    """A duration from the start or the due date, or an absolute time."""
    related_end: bool

    def before_due(self, due: DueDate | None, start: DueDate | None, timezone: ZoneInfo) -> CalendarDuration | None:
        """How long before ``due`` this goes off, or ``None`` if that can't be said of a task with these dates.

        ``due`` and ``start`` are in the zones their lines are written in. It goes off when a client counting days
        in those zones has it go off, and the length is counted on the household's calendar, in ``timezone``.
        """
        if due is None:
            return None
        due_at = at_midnight(due, timezone)
        try:
            if isinstance(self.at, datetime):
                fires = self.at.astimezone(UTC)
            elif self.related_end:
                fires = self.at.after(due_at)
            elif start is None:
                return None
            else:
                fires = self.at.after(at_midnight(start, timezone))
            if fires > due_at.astimezone(UTC):
                return None
            # already counted on the household's calendar, so kept as written: `PT25H` stays 25 hours
            if isinstance(self.at, CalendarDuration) and self.related_end and due_at.tzinfo == timezone:
                return -self.at
            return CalendarDuration.between(fires, due_at.astimezone(timezone))
        # a time or a count of days leaves the years there are, or reaches a broken part of a VTIMEZONE
        except OverflowError, ValueError:
            return None


class _LenientTodo(Todo):
    ignore_exceptions = True


class _LenientAlarm(VAlarm):
    ignore_exceptions = True


class _LenientTimezone(Timezone):
    ignore_exceptions = True


class _LenientStandard(TimezoneStandard):
    ignore_exceptions = True


class _LenientDaylight(TimezoneDaylight):
    ignore_exceptions = True


def _components() -> ComponentFactory:
    """``icalendar``'s components, but those calcify reads keep a malformed value instead of raising."""
    factory = ComponentFactory()
    for component in (_LenientTodo, _LenientAlarm, _LenientTimezone, _LenientStandard, _LenientDaylight):
        factory.add_component_class(component)
    return factory


class _Parser(ComponentIcalParser):
    """Keeps times, triggers and calcify properties as written, always splits CATEGORIES, and caches no timezones.

    Stock ``Component.from_ical`` unescapes ``X-CALCIFY-*`` with ``VALUE=TEXT`` and caches every VTIMEZONE process-wide.
    """

    @override
    def get_factory_for_property(self, name: str, params: Parameters) -> VPROPERTY:
        if name == 'CATEGORIES':  # by VALUE, `VALUE=TEXT` would give a `vText`, which has no `.cats`
            params = Parameters()
        return super().get_factory_for_property(name, params)

    @override
    def handle_property(self, name: str, params: Parameters, vals: str, line: Contentline):
        if self.component is not None and name in _AS_WRITTEN.get(self.component.name or '', ()):
            written = vUnknown(vUnknown.get_value_from_content_line(line), params=params)  # `vals` is unescaped
            # `add` leaves its value parameter unannotated
            self.component.add(name, written, encode=False)  # pyright: ignore[reportUnknownMemberType]
        else:
            super().handle_property(name, params, vals, line)

    @override
    def handle_end_component(self, vals: str):
        if vals.upper() == 'VTIMEZONE':  # the inherited method would cache it
            timezone = self._stack.pop()
            self._stack[-1].add_component(timezone)
        else:
            super().handle_end_component(vals)


def decode(ics: str, *, list_id: ListId, etag: ETag, timezone: ZoneInfo) -> Task:
    """The task in one CalDAV object. ``timezone`` is the household's.

    Raises ``UnreadableTask`` or its subclass ``NoTask``, and nothing else.
    """
    return read(ics, list_id=list_id, etag=etag, timezone=timezone).task


@dataclass(frozen=True, slots=True)
class Reading:
    """A task, and what of its object writing it back needs."""

    todo: Component
    """The VTODO the task was read from."""
    task: Task
    due: DueDate | None
    """The task's, in the zone it is written in: the object's own VTIMEZONE is not moved to the household's."""
    start: DueDate | None
    """As ``due``."""
    triggers: Mapping[int, Trigger]
    """Those of the ``VALARM``s that notify at a time, each by its index among the VTODO's ``VALARM``s."""
    vtimezones: Mapping[str, Timezone]
    """The object's, by TZID."""


def read(ics: str, *, list_id: ListId, etag: ETag, timezone: ZoneInfo) -> Reading:
    """``decode``, along with what of the object writing needs."""
    try:
        return _read(ics, list_id, etag, timezone)
    except NoTask:
        raise
    except Exception as error:  # icalendar raises many types, and no bad object may fail its list
        raise UnreadableTask(f'cannot read the VTODO: {error}') from error


def task_vtodo(todos: Sequence[Container[str]]) -> int:
    """The index of the task among one object's VTODOs: the first without RECURRENCE-ID, or else the first."""
    return next((i for i, todo in enumerate(todos) if 'RECURRENCE-ID' not in todo), 0)


def readable_alarms(
    triggers: Mapping[int, Trigger], due: DueDate | None, start: DueDate | None, timezone: ZoneInfo
) -> Mapping[int, CalendarDuration]:
    """The ``before_due`` of each readable ``VALARM``, by its index, in order. The first is the task's alarm."""
    return {
        index: before
        for index, trigger in triggers.items()
        if (before := trigger.before_due(due, start, timezone)) is not None
    }


def _read(ics: str, list_id: ListId, etag: ETag, timezone: ZoneInfo) -> Reading:
    components = _Parser(ics, _components(), Component.types_factory).parse()
    if not components:
        raise ValueError('no iCalendar component')
    children = [child for calendar in components for child in calendar.subcomponents]
    todos = [child for child in children if child.name == 'VTODO']
    if not todos:
        if all(component.name == 'VCALENDAR' for component in components):
            raise NoTask('no VTODO')
        raise ValueError('no VTODO in a VCALENDAR')
    todo = todos[task_vtodo(todos)]
    uid = read_text(todo, 'UID')
    if not uid:
        raise ValueError('no UID')

    # one without a TZID can't be referred to
    vtimezones = {str(child['TZID']): child for child in children if isinstance(child, Timezone) and 'TZID' in child}

    def when(name: str) -> DueDate | None:
        """A property's time, in the zone it is written in."""
        value = _first(todo, name)
        return None if value is None else read_time(str(value), value.params.get('TZID'), vtimezones, timezone)

    def held(value: DueDate | None) -> DueDate | None:
        return None if value is None else in_zoneinfo(value, timezone)

    def stamp(name: str) -> datetime | None:
        """A time that only says when, so one that can't be read is ``None`` and leaves the task readable."""
        try:
            value = held(when(name))
        except Exception:  # another client's value or parameters can be broken in any way
            return None
        return None if value is None else at_midnight(value, timezone)

    start = when('DTSTART')
    due = when('DUE')
    duration = read_text(todo, 'DURATION')
    if due is None and start is not None and duration is not None:
        due = _end(start, CalendarDuration.parse(duration), timezone)
    valarms = (child for child in todo.subcomponents if child.name == 'VALARM')
    triggers = {
        index: trigger
        for index, valarm in enumerate(valarms)
        if (trigger := _trigger(valarm, vtimezones, timezone)) is not None
    }
    alarm = next(iter(readable_alarms(triggers, due, start, timezone).values()), None)
    completed_at = held(when('COMPLETED'))
    completed = None if completed_at is None else at_midnight(completed_at, timezone)
    priority = _priority(todo)
    state = _state(todo)
    blocked_reason = (read_text(todo, 'COMMENT') or None) if state is TaskState.BLOCKED else None

    task = Task(
        list_id=list_id,
        uid=uid,
        etag=etag,
        summary=read_text(todo, 'SUMMARY') or '',
        description=read_text(todo, 'DESCRIPTION'),
        due=held(due),
        start=held(start),
        status=read_status(read_text(todo, 'STATUS'), completed),
        completed=completed,
        priority=priority,
        categories=tuple(str(category) for line in _all(todo, 'CATEGORIES') for category in line.cats if category),
        alarm=None if alarm is None else Alarm(alarm),
        template_id=read_text(todo, 'X-CALCIFY-TEMPLATE') or None,
        prev_uid=read_text(todo, 'X-CALCIFY-PREV') or None,
        assignee=read_text(todo, 'X-CALCIFY-ASSIGNEE') or None,
        state=state,
        blocked_reason=blocked_reason,
        one_time=read_text(todo, 'X-CALCIFY-ONE-TIME') == 'yes',
        created=stamp('CREATED'),
        modified=stamp('LAST-MODIFIED') or stamp('DTSTAMP'),
    )
    return Reading(todo, task, due, start, triggers, vtimezones)


def _priority(todo: Component) -> int:
    """0, undefined, for one that is out of range or no number."""
    try:
        priority = int(_first(todo, 'PRIORITY') or 0)
    except ValueError:
        return 0
    return priority if 0 <= priority <= 9 else 0


def _state(todo: Component) -> TaskState | None:
    """``None``, to do, for a value that is no state."""
    written = read_text(todo, 'X-CALCIFY-STATE')
    return TaskState(written) if written in TaskState else None


def _trigger(valarm: Component, vtimezones: Mapping[str, Timezone], timezone: ZoneInfo) -> Trigger | None:
    """``None`` for a ``VALARM`` that is no notification at a time.

    That is one with another action, a location alarm, or one with no trigger or a malformed one.
    """
    written = _first(valarm, 'TRIGGER')
    if written is None:
        return None
    value = str(written)
    try:
        at = (
            CalendarDuration.parse(value)
            if 'P' in value
            else at_midnight(read_time(value, written.params.get('TZID'), vtimezones, timezone), timezone)
        )
    except ValueError:
        return None
    if (read_text(valarm, 'ACTION') or '').upper() not in ('DISPLAY', 'AUDIO'):
        return None
    # a location alarm's trigger is a placeholder
    if 'PROXIMITY' in valarm or 'X-APPLE-PROXIMITY' in valarm:
        return None
    return Trigger(at, str(written.params.get('RELATED', '')).upper() == 'END')


def _all(todo: Component, name: str) -> list[Any]:
    """Every line of a property, in order."""
    if name not in todo:
        return []
    value: object = todo[name]
    return value if isinstance(value, list) else [value]


def _first(todo: Component, name: str) -> Any | None:
    return next(iter(_all(todo, name)), None)


def read_text(todo: Component, name: str) -> str | None:
    """The first line of a property as text."""
    value = _first(todo, name)
    return None if value is None else str(value)


def _end(start: DueDate, duration: CalendarDuration, timezone: ZoneInfo) -> DueDate:
    """``start`` plus ``duration``, in the zone of ``start``. A day takes only the whole days of it.

    Where the VTIMEZONE of ``start`` is too broken for that, it is counted in ``timezone``, the household's.
    """
    if isinstance(start, datetime):
        try:
            return duration.after(start).astimezone(start.tzinfo)
        except ValueError:
            return duration.after(start.astimezone(timezone)).astimezone(timezone)
    # towards zero, so a remainder under a day is dropped whichever the sign
    return start + timedelta(days=duration.days + int(duration.seconds / 86400))


def read_status(status: str | None, completed: datetime | None) -> TaskStatus:
    """The status of a VTODO with these ``STATUS`` and ``COMPLETED`` values."""
    written = (status or '').upper()
    if written == 'IN-PROCESS':
        return TaskStatus.NEEDS_ACTION
    if written in TaskStatus:
        return TaskStatus(written)
    return TaskStatus.NEEDS_ACTION if completed is None else TaskStatus.COMPLETED
