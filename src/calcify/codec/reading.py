"""Reading a VTODO as a task."""

from collections.abc import Container, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, override
from zoneinfo import ZoneInfo

from icalendar import Component, Timezone, vUnknown
from icalendar.cal.component_factory import ComponentFactory
from icalendar.parser import Contentline, Parameters
from icalendar.parser.ical.component import ComponentIcalParser
from icalendar.prop import VPROPERTY

from calcify.codec.times import at_midnight, read_time
from calcify.model.tasks import DueDate, ETag, ListId, Task, TaskStatus

_AS_WRITTEN = ('DUE', 'DTSTART', 'COMPLETED', 'X-CALCIFY-TEMPLATE', 'X-CALCIFY-PREV', 'X-CALCIFY-ASSIGNEE')


class UnreadableTask(ValueError):
    """The text holds no VTODO that can be read as a task."""


class _Parser(ComponentIcalParser):
    """Keeps VTODO times and calcify properties as written, always splits CATEGORIES, and caches no timezones.

    Stock ``Component.from_ical`` unescapes ``X-CALCIFY-*`` with ``VALUE=TEXT`` and caches every VTIMEZONE process-wide.
    """

    @override
    def get_factory_for_property(self, name: str, params: Parameters) -> VPROPERTY:
        if name == 'CATEGORIES':  # by VALUE, `VALUE=TEXT` would give a `vText`, which has no `.cats`
            params = Parameters()
        return super().get_factory_for_property(name, params)

    @override
    def handle_property(self, name: str, params: Parameters, vals: str, line: Contentline):
        if self.component is not None and self.component.name == 'VTODO' and name in _AS_WRITTEN:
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

    Raises ``UnreadableTask``, and nothing else.
    """
    return read(ics, list_id=list_id, etag=etag, timezone=timezone)[1]


def read(ics: str, *, list_id: ListId, etag: ETag, timezone: ZoneInfo) -> tuple[Component, Task]:
    """``decode``, along with the VTODO the task was read from."""
    try:
        return _read(ics, list_id, etag, timezone)
    except Exception as error:  # icalendar raises many types, and no bad object may fail its list
        raise UnreadableTask(f'cannot read the VTODO: {error}') from error


def task_vtodo(todos: Sequence[Container[str]]) -> int:
    """The index of the task among one object's VTODOs: the first without RECURRENCE-ID, or else the first."""
    return next((i for i, todo in enumerate(todos) if 'RECURRENCE-ID' not in todo), 0)


def _read(ics: str, list_id: ListId, etag: ETag, timezone: ZoneInfo) -> tuple[Component, Task]:
    components = _Parser(ics, ComponentFactory(), Component.types_factory).parse()
    children = [child for calendar in components for child in calendar.subcomponents]
    todos = [child for child in children if child.name == 'VTODO']
    if not todos:
        raise ValueError('no VTODO')
    todo = todos[task_vtodo(todos)]
    uid = read_text(todo, 'UID')
    if not uid:
        raise ValueError('no UID')

    vtimezones = {str(child['TZID']): child for child in children if isinstance(child, Timezone)}

    def when(name: str) -> DueDate | None:
        value = _first(todo, name)
        return None if value is None else read_time(str(value), value.params.get('TZID'), vtimezones, timezone)

    start = when('DTSTART')
    due = when('DUE')
    duration = _first(todo, 'DURATION')
    if due is None and start is not None and duration is not None:
        due = _end(start, duration.dt)
    completed_at = when('COMPLETED')
    completed = None if completed_at is None else at_midnight(completed_at, timezone)
    priority = int(_first(todo, 'PRIORITY') or 0)

    task = Task(
        list_id=list_id,
        uid=uid,
        etag=etag,
        summary=read_text(todo, 'SUMMARY') or '',
        description=read_text(todo, 'DESCRIPTION'),
        due=due,
        start=start,
        status=read_status(read_text(todo, 'STATUS'), completed),
        completed=completed,
        priority=priority if 0 <= priority <= 9 else 0,
        categories=tuple(str(category) for line in _all(todo, 'CATEGORIES') for category in line.cats if category),
        template_id=read_text(todo, 'X-CALCIFY-TEMPLATE') or None,
        prev_uid=read_text(todo, 'X-CALCIFY-PREV') or None,
        assignee=read_text(todo, 'X-CALCIFY-ASSIGNEE') or None,
    )
    return todo, task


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


def _end(start: DueDate, duration: timedelta) -> DueDate:
    """``start`` plus ``DURATION``: whole days, even written ``PT24H``, keep the time of day; the rest is elapsed."""
    later = start + timedelta(days=duration.days)
    if not isinstance(later, datetime):
        return later
    return (later.astimezone(UTC) + timedelta(seconds=duration.seconds)).astimezone(later.tzinfo)


def read_status(status: str | None, completed: datetime | None) -> TaskStatus:
    """The status of a VTODO with these ``STATUS`` and ``COMPLETED`` values."""
    written = (status or '').upper()
    if written == 'IN-PROCESS':
        return TaskStatus.NEEDS_ACTION
    if written in TaskStatus:
        return TaskStatus(written)
    return TaskStatus.NEEDS_ACTION if completed is None else TaskStatus.COMPLETED
