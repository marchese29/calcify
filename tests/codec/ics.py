"""What the codec tests share: samples, small objects and decoding them."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from calcify.codec import decode, update
from calcify.model.duration import CalendarDuration
from calcify.model.tasks import Alarm, Task

HOUSEHOLD = ZoneInfo('America/Chicago')
SAMPLES = Path(__file__).parent / 'samples'
NOW = datetime(2026, 12, 29, 6, 30, tzinfo=timezone(timedelta(hours=-6)))
STAMP = '20261229T123000Z'
"""``NOW`` as a line writes it."""


def alarm_before(duration: str) -> Alarm:
    return Alarm(CalendarDuration.parse(duration))


def read(ics: str) -> Task:
    return decode(ics, list_id='home', etag='"etag-1"', timezone=HOUSEHOLD)


def sample(name: str) -> str:
    return (SAMPLES / f'{name}.ics').read_text().replace('{U+2028}', '\u2028')


def calendar(*lines: str) -> str:
    return '\r\n'.join(['BEGIN:VCALENDAR', 'VERSION:2.0', *lines, 'END:VCALENDAR', ''])


def vtodo(*lines: str) -> str:
    return calendar('BEGIN:VTODO', 'UID:abc', *lines, 'END:VTODO')


def half_broken_zone_vtodo(good: str, bad: str, *properties: str) -> str:
    """A VTODO beside the VTIMEZONE ``Office``: +0300 from October, and +0400 from March with ``good`` as ``bad``."""
    standard = (
        *('BEGIN:STANDARD', 'DTSTART:19701025T030000', 'RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU'),
        *('TZOFFSETFROM:+0400', 'TZOFFSETTO:+0300', 'END:STANDARD'),
    )
    daylight = (
        *('BEGIN:DAYLIGHT', 'DTSTART:19700329T020000', 'RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU'),
        *('TZOFFSETFROM:+0300', 'TZOFFSETTO:+0400', 'END:DAYLIGHT'),
    )
    broken = (bad if line == good else line for line in daylight)
    vtimezone = ('BEGIN:VTIMEZONE', 'TZID:Office', *standard, *broken, 'END:VTIMEZONE')
    return calendar(*vtimezone, 'BEGIN:VTODO', 'UID:abc', *properties, 'END:VTODO')


def save(ics: str, task: Task) -> str:
    return update(ics, task, now=NOW, timezone=HOUSEHOLD)


def change(ics: str, **fields: Any) -> str:
    return save(ics, replace(read(ics), **fields))


def lines(ics: str) -> list[str]:
    return ics.split('\r\n')


def named(ics: str, name: str) -> list[str]:
    return [line for line in lines(ics) if line.startswith((f'{name}:', f'{name};'))]
