"""Writing a task as a VTODO."""

import re
from collections.abc import Iterable, Mapping, Sequence, Set
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from icalendar import Timezone

from calcify.codec.lines import FirstLine, edit, join, scan, split
from calcify.codec.reading import Reading, read, read_status, read_text, readable_alarms
from calcify.codec.times import (
    LAST_YEAR,
    ZonedTime,
    as_read,
    covers,
    instant,
    make_vtimezone,
    write_time,
    write_utc,
)
from calcify.model.duration import CalendarDuration
from calcify.model.ports import UnwritableTask
from calcify.model.tasks import DueDate, Task, TaskState, at_midnight, start_refusal

_PRODID = '-//calcify//calcify//EN'

# iCalendar text can't hold these; tab and line breaks it can
_TEXT_CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')
_CONTROL = re.compile(r'[\x00-\x1f\x7f]')
_NOT_IN_A_CALCIFY_VALUE = re.compile(r'[,;\x00-\x1f\x7f]')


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

    The exception: a new status removes ``PERCENT-COMPLETE``.

    Raises ``UnreadableTask`` or ``UnwritableTask``.
    """
    reading = read(ics, list_id=task.list_id, etag=task.etag, timezone=timezone)
    todo, old = reading.todo, reading.task
    if task.uid != old.uid:
        raise UnwritableTask(f"the uid {task.uid!r} is not the object's {old.uid!r}")
    properties = _properties(task, timezone)
    fields = (*properties, 'alarm', 'blocked_reason')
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
    if 'status' in changed:  # or a reopened task stays done in clients that go by the percentage
        others['PERCENT-COMPLETE'] = None
    if 'completed' in changed and read_status(read_text(todo, 'STATUS'), task.completed) != task.status:
        written.add('status')
    stamp = write_utc(now)
    others |= {'DTSTAMP': f'DTSTAMP{stamp}', 'LAST-MODIFIED': f'LAST-MODIFIED{stamp}'}

    alarms, new_alarm = _alarm_edits(reading, task, written, timezone)

    rewritten = [value for field, value in properties.items() if field in written]
    lines = others | {value.name: value.line for value in rewritten}
    vtimezones = _vtimezones(rewritten, properties.values(), reading.vtimezones)
    comment = _comment(task.blocked_reason, held=old.blocked_reason)
    return edit(scan(ics), lines, vtimezones, first_lines=comment, alarms=alarms, new_alarm=new_alarm)


def create(task: Task, *, now: datetime, timezone: ZoneInfo) -> str:
    """A new ``VCALENDAR`` holding ``task``. Raises ``UnwritableTask``."""
    if not task.uid or _CONTROL.search(task.uid):
        raise UnwritableTask(f'not a uid: {task.uid!r}')
    properties = _properties(task, timezone)
    _check(task, {*properties, 'alarm', 'blocked_reason'}, timezone)
    skeleton = [
        'BEGIN:VCALENDAR',
        'VERSION:2.0',
        f'PRODID:{_PRODID}',
        'BEGIN:VTODO',
        'END:VTODO',
        'END:VCALENDAR',
    ]
    stamp = write_utc(now)
    lines = {'UID': f'UID:{_escape(task.uid)}', 'DTSTAMP': f'DTSTAMP{stamp}', 'CREATED': f'CREATED{stamp}'}
    lines |= {value.name: value.line for value in properties.values()}
    due = as_read(task.due, timezone)
    new_alarm = []
    if task.alarm is not None and due is not None:  # `_check` refuses an alarm without a due date
        new_alarm = _valarm(task.alarm.before_due, due, timezone)
    vtimezones = _vtimezones(properties.values(), properties.values(), {})
    comment = _comment(task.blocked_reason, held=None)
    return edit(scan(join(skeleton)), lines, vtimezones, first_lines=comment, alarms={}, new_alarm=new_alarm)


def _comment(reason: str | None, *, held: str | None) -> Mapping[str, FirstLine]:
    """The edit that makes an object whose blocked reason reads as ``held`` read as ``reason``.

    A first ``COMMENT`` that isn't read as the reason is another client's, and stays.
    """
    if reason == held:
        return {}
    line = None if reason is None else f'COMMENT:{_escape(reason)}'
    return {'COMMENT': FirstLine(line, replaces=held is not None)}


def _alarm_edits(
    reading: Reading, task: Task, written: Set[str], timezone: ZoneInfo
) -> tuple[Mapping[int, str | None], Sequence[str]]:
    """The edits to the ``VALARM``s there are, as ``lines.edit`` takes them, and the lines of one to add.

    ``written`` names the fields being written. A ``VALARM`` that wasn't readable is left alone.
    """
    if not written & {'alarm', 'due', 'start'}:
        return {}, []
    triggers = reading.triggers
    readable = readable_alarms(triggers, reading.due, reading.start, timezone)
    # nominal days depend on the zone each date is in once written
    due = as_read(task.due, timezone) if 'due' in written else reading.due
    start = as_read(task.start, timezone) if 'start' in written else reading.start
    if task.alarm is None or due is None:  # `_check` refuses an alarm without a due date
        return (dict.fromkeys(readable) if 'alarm' in written else {}), []
    first = next(iter(readable), None)
    if first is None:
        return {}, _valarm(task.alarm.before_due, due, timezone)
    if 'alarm' not in written and triggers[first].before_due(due, start, timezone) == task.alarm.before_due:
        return {}, []
    return {first: _trigger_line(task.alarm.before_due, due, timezone)}, []


def _trigger_line(before_due: CalendarDuration, due: DueDate, timezone: ZoneInfo) -> str:
    """A ``RELATED=END`` trigger that fires ``before_due`` before ``due`` in a client counting from the ``DUE`` line.

    ``due`` is in the zone that line is written in: the client counts days on its calendar, calcify on the household's.
    """
    due_at = at_midnight(due, timezone)
    fires = (-before_due).after(due_at.astimezone(timezone))
    offset = -before_due
    try:
        counts_alike = offset.after(due_at) == fires
    except ValueError:  # the days reach a broken part of the VTIMEZONE of ``due``
        counts_alike = False
    if not counts_alike:  # elapsed time means the same on every calendar
        offset = CalendarDuration(seconds=(fires - due_at.astimezone(UTC)) // timedelta(seconds=1))
    return f'TRIGGER;RELATED=END:{offset}'


def _valarm(before_due: CalendarDuration, due: DueDate, timezone: ZoneInfo) -> list[str]:
    trigger = _trigger_line(before_due, due, timezone)
    return ['BEGIN:VALARM', 'ACTION:DISPLAY', 'DESCRIPTION:Reminder', trigger, 'END:VALARM']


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
    """The property that holds each field of ``task``.

    Not the alarm, which is a ``VALARM``, nor the blocked reason, which is only the first ``COMMENT``.
    """

    def time(name: str, value: DueDate | None) -> _Property:
        if value is None:
            return _Property(name, None)
        try:
            return _Property(name, *write_time(value, timezone))
        except OverflowError as error:
            raise UnwritableTask(f'a time outside the years that can be written: {value}') from error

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
        'state': raw('X-CALCIFY-STATE', task.state),
        'one_time': raw('X-CALCIFY-ONE-TIME', 'yes' if task.one_time else None),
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
        ('blocked_reason', (task.blocked_reason or '',)),
    ):
        if field in fields and any(_TEXT_CONTROL.search(value) for value in values):
            raise UnwritableTask(f'a control character in {field}')
    # the state is checked too: a reason kept through a state change would leave the old COMMENT as another
    # client's, and it would come back as the reason at the next blocking
    if fields & {'state', 'blocked_reason'} and task.blocked_reason is not None and task.state != TaskState.BLOCKED:
        raise UnwritableTask('a blocked reason on a task that is not blocked')
    if 'blocked_reason' in fields and task.blocked_reason == '':
        raise UnwritableTask('an empty blocked reason')
    if 'categories' in fields and '' in task.categories:
        raise UnwritableTask('an empty category')
    for field, value in (('start', task.start), ('due', task.due), ('completed', task.completed)):
        if field in fields and isinstance(value, datetime) and value.microsecond:
            raise UnwritableTask(f'a fraction of a second in {field}: {value}')
    for field, value in (('start', task.start), ('due', task.due)):
        written = as_read(value, timezone)  # the year on the line, which may not be the year of a fixed offset
        if field in fields and written is not None and written.year > LAST_YEAR:
            raise UnwritableTask(f'{field} is after the year {LAST_YEAR}: {value}')
    if fields & {'alarm', 'due'} and task.alarm is not None:
        if task.due is None:
            raise UnwritableTask('an alarm on a task with no due date')
        if task.alarm.before_due.is_negative:
            raise UnwritableTask(f'an alarm after the due date: {task.alarm.before_due}')
        due_at = at_midnight(task.due, timezone)
        try:
            _ = due_at.astimezone(UTC).astimezone(timezone)  # both are needed to write a trigger and read it back
            (-task.alarm.before_due).after(due_at)
        except OverflowError as error:
            message = f'no alarm can be written {task.alarm.before_due} before the due date {task.due}'
            raise UnwritableTask(message) from error
    if 'priority' in fields and not 0 <= task.priority <= 9:
        raise UnwritableTask(f'priority {task.priority} is not between 0 and 9')
    if fields & {'due', 'start'} and task.due is not None and task.start is not None:
        if (refusal := start_refusal(task.start, task.due, timezone)) is not None:
            raise UnwritableTask(refusal)
