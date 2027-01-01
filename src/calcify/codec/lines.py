"""The content lines of an object's text, edited in place so that every other line stays as it was.

``icalendar`` re-serializing a component rewrites unknown values, reorders repeated properties and refolds lines.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from icalendar.parser import Contentline
from icalendar.parser.content_line import NEWLINE, UFOLD

from calcify.codec.reading import task_vtodo

# A line break that no fold follows. It splits where `icalendar` does, keeping each line's folds with it.
_END_OF_LINE = re.compile(r'\r?\n(?![ \t]|\r?\n)')


@dataclass(frozen=True, slots=True)
class AlarmLines:
    """Where one ``VALARM`` is."""

    span: range
    """From its BEGIN to its END."""
    triggers: Sequence[int]


@dataclass(frozen=True, slots=True)
class CalendarText:
    """The lines of one object, and where the VTODO that ``decode`` reads keeps its properties and alarms."""

    lines: Sequence[str]
    properties: Mapping[str, Sequence[int]]
    """The positions of each of the VTODO's own lines, by property name."""
    new_property_at: int
    """Before the VTODO's first subcomponent, or else its end."""
    new_component_at: int
    """Before the VCALENDAR's first component."""
    vtimezones: Mapping[str, range]
    """Where each VTIMEZONE is, from its BEGIN to its END, by TZID."""
    alarms: Sequence[AlarmLines]
    """The VTODO's ``VALARM``s, in order."""
    new_alarm_at: int
    """The VTODO's end."""


@dataclass(frozen=True, slots=True)
class FirstLine:
    """An edit of the first line of a property that can have several. The others stay."""

    line: str | None
    """``None`` means no line, which only makes sense with ``replaces``."""
    replaces: bool
    """Whether the first old line goes. Otherwise ``line`` goes before it."""


@dataclass(slots=True)
class _Todo:
    properties: dict[str, list[int]]
    new_property_at: int | None
    new_component_at: int
    alarms: list[AlarmLines]
    end: int | None = None


def split(ics: str) -> list[str]:
    """The content lines, folded as written. Characters such as U+2028 don't end a line."""
    lines = _END_OF_LINE.split(ics)
    if not lines[-1]:
        lines.pop()
    return lines


def join(lines: Sequence[str]) -> str:
    return ''.join(f'{NEWLINE.sub("\r\n", line)}\r\n' for line in lines)


def fold(line: str) -> str:
    return Contentline(line).to_ical().decode()


def scan(ics: str) -> CalendarText:
    """``ics`` must be an object that ``decode`` can read."""
    lines = split(ics)
    todos: list[_Todo] = []
    vtimezones: dict[str, range] = {}
    depth = 0
    component = ''  # the VCALENDAR's child that the line is in
    component_at = 0  # its BEGIN
    tzid: str | None = None  # of the VTIMEZONE that the line is in
    new_component_at: int | None = None
    alarm_at: int | None = None  # the BEGIN of the VALARM that the line is in
    triggers: list[int] = []
    for position, line in enumerate(lines):
        name, value = _name_and_value(line)
        if name == 'BEGIN':
            if depth == 0:
                new_component_at = None
            elif depth == 1:
                component, component_at, tzid = value.upper(), position, None
                new_component_at = position if new_component_at is None else new_component_at
                if component == 'VTODO':
                    todos.append(_Todo({}, None, new_component_at, []))
            elif depth == 2 and component == 'VTODO':
                if todos[-1].new_property_at is None:
                    todos[-1].new_property_at = position
                if value.upper() == 'VALARM':
                    alarm_at, triggers = position, []
            depth += 1
        elif name == 'END':
            depth -= 1
            if depth == 2 and alarm_at is not None:
                todos[-1].alarms.append(AlarmLines(range(alarm_at, position + 1), triggers))
                alarm_at = None
            elif depth == 1 and component == 'VTODO':
                todos[-1].end = position
                if todos[-1].new_property_at is None:
                    todos[-1].new_property_at = position
            elif depth == 1 and component == 'VTIMEZONE' and tzid is not None:
                vtimezones[tzid] = range(component_at, position + 1)
        elif depth == 3 and alarm_at is not None and name == 'TRIGGER':
            triggers.append(position)
        elif depth == 2 and component == 'VTODO':
            todos[-1].properties.setdefault(name, []).append(position)
        elif depth == 2 and component == 'VTIMEZONE' and name == 'TZID':
            tzid = value
    todo = todos[task_vtodo([todo.properties for todo in todos])]
    assert todo.new_property_at is not None and todo.end is not None  # a readable VTODO has its END
    return CalendarText(
        lines,
        todo.properties,
        todo.new_property_at,
        todo.new_component_at,
        vtimezones,
        todo.alarms,
        todo.end,
    )


def edit(
    text: CalendarText,
    properties: Mapping[str, str | None],
    vtimezones: Mapping[str, Sequence[str]],
    *,
    first_lines: Mapping[str, FirstLine],
    alarms: Mapping[int, str | None],
    new_alarm: Sequence[str],
) -> str:
    """``text`` with each property in ``properties`` left with that one line, or none, and ``vtimezones`` added.

    A property's line keeps the place of its first old one. ``first_lines`` edits only the first line of each of its
    properties. ``alarms`` does what ``properties`` does to the ``TRIGGER`` of the VALARM at each index, ``None``
    removing the whole VALARM. ``new_alarm`` goes at the VTODO's end. Each of ``vtimezones`` replaces the one there is
    for its TZID. They and ``new_alarm`` are lines that are already folded.
    """
    lines: list[str | None] = list(text.lines)

    def replace_at(positions: Sequence[int], line: str) -> None:
        for position in positions:
            lines[position] = None
        lines[positions[0]] = fold(line)

    added: list[str] = []
    for name, line in properties.items():
        positions = text.properties.get(name, ())
        if line is None:
            for position in positions:
                lines[position] = None
        elif positions:
            replace_at(positions, line)
        else:
            added.append(fold(line))
    for name, first in first_lines.items():
        line = None if first.line is None else fold(first.line)
        positions = text.properties.get(name, ())
        if not positions:
            if line is not None:
                added.append(line)
        elif first.replaces:
            lines[positions[0]] = line
        elif line is not None:
            # both lines in the old one's slot, so that no position moves
            lines[positions[0]] = f'{line}\r\n{text.lines[positions[0]]}'
    for index, trigger in alarms.items():
        alarm = text.alarms[index]
        if trigger is None:
            for position in alarm.span:
                lines[position] = None
        else:
            replace_at(alarm.triggers, trigger)
    for tzid in vtimezones:
        for position in text.vtimezones.get(tzid, ()):
            lines[position] = None
    # the later positions first, so the earlier ones still hold
    lines[text.new_alarm_at : text.new_alarm_at] = new_alarm
    lines[text.new_property_at : text.new_property_at] = added
    lines[text.new_component_at : text.new_component_at] = [line for added in vtimezones.values() for line in added]
    return join([line for line in lines if line is not None])


def _name_and_value(line: str) -> tuple[str, str]:
    try:
        name, _, value = Contentline(UFOLD.sub('', line).rstrip('\r\n')).parts()
    except ValueError:  # a blank line, or one `icalendar` skips too
        return '', ''
    return name.upper(), value
