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
class CalendarText:
    """The lines of one object, and where the VTODO that ``decode`` reads keeps its properties."""

    lines: Sequence[str]
    properties: Mapping[str, Sequence[int]]
    """The positions of each of the VTODO's own lines, by property name."""
    new_property_at: int
    """Before the VTODO's first subcomponent, or else its end."""
    new_component_at: int
    """Before the VCALENDAR's first component."""
    tzids: frozenset[str]
    """The timezones that already have a VTIMEZONE."""


@dataclass(slots=True)
class _Todo:
    properties: dict[str, list[int]]
    new_property_at: int | None
    new_component_at: int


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
    tzids: set[str] = set()
    depth = 0
    component = ''  # the VCALENDAR's child that the line is in
    new_component_at: int | None = None
    for position, line in enumerate(lines):
        name, value = _name_and_value(line)
        if name == 'BEGIN':
            if depth == 0:
                new_component_at = None
            elif depth == 1:
                component = value.upper()
                new_component_at = position if new_component_at is None else new_component_at
                if component == 'VTODO':
                    todos.append(_Todo({}, None, new_component_at))
            elif depth == 2 and component == 'VTODO' and todos[-1].new_property_at is None:
                todos[-1].new_property_at = position
            depth += 1
        elif name == 'END':
            depth -= 1
            if depth == 1 and component == 'VTODO' and todos[-1].new_property_at is None:
                todos[-1].new_property_at = position
        elif depth == 2 and component == 'VTODO':
            todos[-1].properties.setdefault(name, []).append(position)
        elif depth == 2 and component == 'VTIMEZONE' and name == 'TZID':
            tzids.add(value)
    todo = todos[task_vtodo([todo.properties for todo in todos])]
    assert todo.new_property_at is not None  # a readable VTODO has its END
    return CalendarText(lines, todo.properties, todo.new_property_at, todo.new_component_at, frozenset(tzids))


def edit(text: CalendarText, properties: Mapping[str, str | None], components: Sequence[str]) -> str:
    """``text`` with each property in ``properties`` left with that one line, or none, and ``components`` added.

    A property's line keeps the place of its first old one. ``components`` are lines that are already folded.
    """
    lines: list[str | None] = list(text.lines)
    added: list[str] = []
    for name, line in properties.items():
        positions = text.properties.get(name, ())
        for position in positions:
            lines[position] = None
        if line is None:
            continue
        if positions:
            lines[positions[0]] = fold(line)
        else:
            added.append(fold(line))
    # the later position first, so the earlier one still holds
    lines[text.new_property_at : text.new_property_at] = added
    lines[text.new_component_at : text.new_component_at] = components
    return join([line for line in lines if line is not None])


def _name_and_value(line: str) -> tuple[str, str]:
    try:
        name, _, value = Contentline(UFOLD.sub('', line).rstrip('\r\n')).parts()
    except ValueError:  # a blank line, or one `icalendar` skips too
        return '', ''
    return name.upper(), value
