"""What the codec tests share: samples, small objects and decoding them."""

from pathlib import Path
from zoneinfo import ZoneInfo

from calcify.codec import decode
from calcify.model.tasks import Task

HOUSEHOLD = ZoneInfo('America/Chicago')
SAMPLES = Path(__file__).parent / 'samples'


def read(ics: str) -> Task:
    return decode(ics, list_id='home', etag='"etag-1"', timezone=HOUSEHOLD)


def sample(name: str) -> str:
    return (SAMPLES / f'{name}.ics').read_text().replace('{U+2028}', '\u2028')


def calendar(*lines: str) -> str:
    return '\r\n'.join(['BEGIN:VCALENDAR', 'VERSION:2.0', *lines, 'END:VCALENDAR', ''])


def vtodo(*lines: str) -> str:
    return calendar('BEGIN:VTODO', 'UID:abc', *lines, 'END:VTODO')
