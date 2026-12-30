"""Writing a task as a VTODO."""

import re
from collections.abc import Iterable, Mapping, Sequence, Set
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from icalendar import Timezone, vDuration

from calcify.codec.lines import edit, join, scan, split
from calcify.codec.reading import Trigger, read, read_status, read_text, readable_alarms
from calcify.codec.times import (
    ZonedTime,
    as_read,
    at_midnight,
    covers,
    instant,
    make_vtimezone,
    write_time,
    write_utc,
)
from calcify.model.tasks import Alarm, DueDate, Task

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
    zoned: ZonedTime | None = None
    """The time ``value`` writes with a TZID, which needs a VTIMEZONE."""

    @property
    def line(self) -> str | None:
        return None if self.value is None else f'{self.name}{self.value}'


def update(ics: str, task: Task, *, now: datetime, timezone: ZoneInfo) -> str:
    """``ics`` with the fields of ``task`` that differ from it rewritten, and every other line as it was.

    Raises ``UnreadableTask`` or ``UnwritableTask``.
    """
    reading = read(ics, list_id=task.list_id, etag=task.etag, timezone=timezone)
    todo, old = reading.todo, reading.task
    if task.uid != old.uid:
        raise UnwritableTask(f"the uid {task.uid!r} is not the object's {old.uid!r}")
    properties = _properties(task, timezone)
    fields = (*properties, 'alarm')
    changed = {field for field in fields if instant(getattr(old, field)) != instant(getattr(task, field))}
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

    alarms, new_alarm = _alarm_edits(old, task, reading.triggers, changed, timezone)

    rewritten = [value for field, value in properties.items() if field in written]
    lines = others | {value.name: value.line for value in rewritten}
    vtimezones = _vtimezones(rewritten, properties.values(), reading.vtimezones)
    return edit(scan(ics), lines, vtimezones, alarms=alarms, new_alarm=new_alarm)


def create(task: Task, *, now: datetime, timezone: ZoneInfo) -> str:
    """A new ``VCALENDAR`` holding ``task``. Raises ``UnwritableTask``."""
    if not task.uid or _CONTROL.search(task.uid):
        raise UnwritableTask(f'not a uid: {task.uid!r}')
    properties = _properties(task, timezone)
    _check(task, {*properties, 'alarm'}, timezone)
    skeleton = [
        'BEGIN:VCALENDAR',
        'VERSION:2.0',
        f'PRODID:{_PRODID}',
        'BEGIN:VTODO',
        'END:VTODO',
        'END:VCALENDAR',
    ]
    lines = {'UID': f'UID:{_escape(task.uid)}', 'DTSTAMP': f'DTSTAMP{write_utc(now)}'}
    lines |= {value.name: value.line for value in properties.values()}
    new_alarm = [] if task.alarm is None else _valarm(task.alarm)
    vtimezones = _vtimezones(properties.values(), properties.values(), {})
    return edit(scan(join(skeleton)), lines, vtimezones, alarms={}, new_alarm=new_alarm)


def _alarm_edits(
    old: Task, task: Task, triggers: Mapping[int, Trigger], changed: Set[str], timezone: ZoneInfo
) -> tuple[Mapping[int, str | None], Sequence[str]]:
    """The edits to the ``VALARM``s there are, as ``lines.edit`` takes them, and the lines of one to add.

    A ``VALARM`` that wasn't readable is left alone.
    """
    if not changed & {'alarm', 'due', 'start'}:
        return {}, []
    readable = readable_alarms(triggers, old.due, old.start, timezone)
    if task.alarm is None:
        return (dict.fromkeys(readable) if 'alarm' in changed else {}), []
    first = next(iter(readable), None)
    if first is None:
        return {}, _valarm(task.alarm)
    trigger = triggers[first]
    # nominal days depend on the zone the start is in once written
    start = as_read(task.start, timezone) if 'start' in changed else old.start
    if 'alarm' not in changed and trigger.before_due(task.due, start, timezone) == task.alarm.before_due:
        return {}, []
    return {first: _trigger_line(task.alarm)}, []


def _trigger_line(alarm: Alarm) -> str:
    return f'TRIGGER;RELATED=END:{vDuration(-alarm.before_due).to_ical().decode()}'


def _valarm(alarm: Alarm) -> list[str]:
    return ['BEGIN:VALARM', 'ACTION:DISPLAY', 'DESCRIPTION:Reminder', _trigger_line(alarm), 'END:VALARM']


def _vtimezones(
    written: Iterable[_Property], properties: Iterable[_Property], existing: Mapping[str, Timezone]
) -> Mapping[str, Sequence[str]]:
    """The lines of a VTIMEZONE for each zone that a time in ``written`` names and ``existing`` doesn't cover, by TZID.

    Each takes in the times of all ``properties`` in its zone.
    """
    uncovered = dict.fromkeys(
        value.zoned.zone
        for value in written
        if value.zoned is not None
        and (value.zoned.zone.key not in existing or not covers(existing[value.zoned.zone.key], value.zoned))
    )
    times = [value.zoned for value in properties if value.zoned is not None]
    return {
        zone.key: split(
            make_vtimezone(zone, [time.wall.year for time in times if time.zone == zone]).to_ical().decode()
        )
        for zone in uncovered
    }


def _properties(task: Task, timezone: ZoneInfo) -> dict[str, _Property]:
    """The property that holds each field of ``task``. The alarm has none: it is a ``VALARM``."""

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
    if fields & {'alarm', 'due'} and task.alarm is not None:
        if task.due is None:
            raise UnwritableTask('an alarm on a task with no due date')
        if task.alarm.before_due < timedelta(0):
            raise UnwritableTask(f'an alarm after the due date: {task.alarm.before_due}')
    if 'priority' in fields and not 0 <= task.priority <= 9:
        raise UnwritableTask(f'priority {task.priority} is not between 0 and 9')
    if fields & {'due', 'start'} and task.due is not None and task.start is not None:
        if isinstance(task.due, datetime) != isinstance(task.start, datetime):
            raise UnwritableTask('one of due and start is a day and the other a time')
        if at_midnight(task.due, timezone).astimezone(UTC) < at_midnight(task.start, timezone).astimezone(UTC):
            raise UnwritableTask('due is before start')
