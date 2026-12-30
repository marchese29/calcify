"""Writing a task as a VTODO."""

import re
from collections.abc import Set
from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from icalendar import Timezone

from calcify.codec.lines import CalendarText, edit, join, scan, split
from calcify.codec.reading import read, read_status, read_text
from calcify.codec.times import at_midnight, instant, write_time, write_utc
from calcify.model.tasks import DueDate, Task

_PRODID = '-//calcify//calcify//EN'

# iCalendar text can't hold these; tab and line breaks it can
_TEXT_CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')
_CONTROL = re.compile(r'[\x00-\x1f\x7f]')
_NOT_IN_A_CALCIFY_VALUE = re.compile(r'[,;\x00-\x1f\x7f]')


class UnwritableTask(ValueError):
    """The task holds a value that can't be written validly, or would not read back."""


@dataclass(frozen=True, slots=True)
class _Property:
    name: str
    value: str | None
    """Everything after the name, parameters included. ``None`` means no line."""
    zone: ZoneInfo | None = None
    """The zone ``value`` names, which needs a VTIMEZONE."""

    @property
    def line(self) -> str | None:
        return None if self.value is None else f'{self.name}{self.value}'


def update(ics: str, task: Task, *, now: datetime, timezone: ZoneInfo) -> str:
    """``ics`` with the fields of ``task`` that differ from it rewritten, and every other line as it was.

    ``task.alarm`` is not written. Raises ``UnreadableTask`` or ``UnwritableTask``.
    """
    todo, old = read(ics, list_id=task.list_id, etag=task.etag, timezone=timezone)
    if task.uid != old.uid:
        raise UnwritableTask(f"the uid {task.uid!r} is not the object's {old.uid!r}")
    properties = _properties(task, timezone)
    changed = {field for field in properties if instant(getattr(old, field)) != instant(getattr(task, field))}
    if not changed:
        return join(split(ics))
    _check(task, changed, timezone)

    written = set(changed)
    others: dict[str, str | None] = {}
    if changed & {'due', 'start'} and 'DURATION' in todo:
        others['DURATION'] = None
        if 'DUE' not in todo:  # the due date came from the DURATION
            written.add('due')
    if 'completed' in changed and read_status(read_text(todo, 'STATUS'), task.completed) != task.status:
        written.add('status')
    stamp = write_utc(now)
    others |= {'DTSTAMP': f'DTSTAMP{stamp}', 'LAST-MODIFIED': f'LAST-MODIFIED{stamp}'}

    return _write(scan(ics), [value for field, value in properties.items() if field in written], others)


def create(task: Task, *, now: datetime, timezone: ZoneInfo) -> str:
    """A new ``VCALENDAR`` holding ``task``, without its alarm. Raises ``UnwritableTask``."""
    if not task.uid or _CONTROL.search(task.uid):
        raise UnwritableTask(f'not a uid: {task.uid!r}')
    properties = _properties(task, timezone)
    _check(task, properties.keys(), timezone)
    skeleton = [
        'BEGIN:VCALENDAR',
        'VERSION:2.0',
        f'PRODID:{_PRODID}',
        'BEGIN:VTODO',
        'END:VTODO',
        'END:VCALENDAR',
    ]
    others: dict[str, str | None] = {'UID': f'UID:{_escape(task.uid)}', 'DTSTAMP': f'DTSTAMP{write_utc(now)}'}
    return _write(scan(join(skeleton)), list(properties.values()), others)


def _write(text: CalendarText, properties: list[_Property], others: dict[str, str | None]) -> str:
    lines = others | {written.name: written.line for written in properties}
    zones = {written.zone.key: written.zone for written in properties if written.zone is not None}
    vtimezones = [
        line
        for tzid, zone in zones.items()
        if tzid not in text.tzids
        # not `from_tzid`, which leaves a lookup cached for the whole process
        for line in split(Timezone.from_tzinfo(zone, tzid).to_ical().decode())
    ]
    return edit(text, lines, vtimezones)


def _properties(task: Task, timezone: ZoneInfo) -> dict[str, _Property]:
    """The property that holds each field of ``task``."""

    def time(name: str, value: DueDate | None) -> _Property:
        return _Property(name, None) if value is None else _Property(name, *write_time(value, timezone))

    def text(name: str, value: str | None) -> _Property:
        return _Property(name, None if value is None else f':{_escape(value)}')

    def raw(name: str, value: str | None) -> _Property:
        return _Property(name, None if value is None else f':{value}')

    categories = ','.join(_escape(category) for category in task.categories)
    return {
        'summary': text('SUMMARY', task.summary or None),
        'description': text('DESCRIPTION', task.description),
        'start': time('DTSTART', task.start),
        'due': time('DUE', task.due),
        'status': raw('STATUS', task.status),
        'completed': _Property('COMPLETED', None if task.completed is None else write_utc(task.completed)),
        'priority': raw('PRIORITY', str(task.priority) if task.priority else None),
        'categories': _Property('CATEGORIES', f':{categories}' if task.categories else None),
        'template_id': raw('X-CALCIFY-TEMPLATE', task.template_id),
        'prev_uid': raw('X-CALCIFY-PREV', task.prev_uid),
        'assignee': raw('X-CALCIFY-ASSIGNEE', task.assignee),
    }


def _escape(text: str) -> str:
    """An iCalendar TEXT value. ``icalendar``'s own escaping turns a literal ``\\N`` into a line break."""
    for old, new in (('\\', '\\\\'), (';', '\\;'), (',', '\\,'), ('\r\n', '\\n'), ('\r', '\\n'), ('\n', '\\n')):
        text = text.replace(old, new)
    return text


def _check(task: Task, fields: Set[str], timezone: ZoneInfo) -> None:
    """Refuses the values in ``fields`` that can't be written. Other fields may be left as another client had them."""
    for field, value in (
        ('template_id', task.template_id),
        ('prev_uid', task.prev_uid),
        ('assignee', task.assignee),
    ):
        if field in fields and value is not None and (not value or _NOT_IN_A_CALCIFY_VALUE.search(value)):
            raise UnwritableTask(f'not a value for {field}: {value!r}')
    for field, values in (
        ('summary', (task.summary,)),
        ('description', (task.description or '',)),
        ('categories', task.categories),
    ):
        if field in fields and any(_TEXT_CONTROL.search(value) for value in values):
            raise UnwritableTask(f'a control character in {field}')
    if 'categories' in fields and '' in task.categories:
        raise UnwritableTask('an empty category')
    if 'priority' in fields and not 0 <= task.priority <= 9:
        raise UnwritableTask(f'priority {task.priority} is not between 0 and 9')
    if fields & {'due', 'start'} and task.due is not None and task.start is not None:
        if isinstance(task.due, datetime) != isinstance(task.start, datetime):
            raise UnwritableTask('one of due and start is a day and the other a time')
        if at_midnight(task.due, timezone).astimezone(UTC) < at_midnight(task.start, timezone).astimezone(UTC):
            raise UnwritableTask('due is before start')
