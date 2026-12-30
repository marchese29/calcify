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


def save(ics: str, task: Task) -> str:
    return update(ics, task, now=NOW, timezone=HOUSEHOLD)


def change(ics: str, **fields: Any) -> str:
    return save(ics, replace(read(ics), **fields))


def lines(ics: str) -> list[str]:
    return ics.split('\r\n')


def named(ics: str, name: str) -> list[str]:
    return [line for line in lines(ics) if line.startswith((f'{name}:', f'{name};'))]
