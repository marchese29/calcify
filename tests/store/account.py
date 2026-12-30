"""What the store tests share about the account on the test server."""

import logging
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import httpx2
import pytest

from calcify.model.config import CalDavConfig
from tests.support.caldav import CalDavAccount, CalDavServerError
from tests.support.caldav_client import NAMESPACES, calendar_home, put_object

TIMEZONE = ZoneInfo('America/Los_Angeles')


def account_config(account: CalDavAccount, exclude: tuple[str, ...] = ()) -> CalDavConfig:
    return CalDavConfig(account.url, account.username, account.password, exclude)


def make_mixed_calendar(client: httpx2.Client, segment: str, name: str) -> str:
    """Make a calendar that takes both tasks and events, and return its URL."""
    url = urljoin(calendar_home(client), f'{segment}/')
    body = f"""<c:mkcalendar {NAMESPACES}><d:set><d:prop><d:displayname>{name}</d:displayname>
        <c:supported-calendar-component-set><c:comp name="VTODO"/><c:comp name="VEVENT"/>
        </c:supported-calendar-component-set>
    </d:prop></d:set></c:mkcalendar>"""
    made = client.request('MKCALENDAR', url, content=body)
    if made.status_code != 201:
        raise CalDavServerError(f'MKCALENDAR {made.request.url} gave {made.status_code}:\n{made.text}')
    return url


UNREADABLE = ('DTSTART:99991231T200000', 'DURATION:PT1M')
"""Lines a server takes that calcify can't read: in ``TIMEZONE`` the due date they give is past the last year."""


def vtodo(uid: str, *lines: str) -> list[str]:
    return ['BEGIN:VTODO', f'UID:{uid}', 'DTSTAMP:20261201T000000Z', *lines, 'END:VTODO']


def put_task(client: httpx2.Client, url: str, uid: str, *lines: str) -> None:
    """Store a task whose summary is its UID, unless `lines` give another."""
    summary = [] if any(line.startswith('SUMMARY') for line in lines) else [f'SUMMARY:{uid}']
    put_object(client, url, vtodo(uid, *summary, *lines))


def put_event(client: httpx2.Client, url: str, uid: str, *lines: str) -> None:
    event = ['BEGIN:VEVENT', f'UID:{uid}', 'DTSTAMP:20261201T000000Z', 'DTSTART:20261201T090000Z', *lines, 'END:VEVENT']
    put_object(client, url, event)


def warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    """What calcify has logged as a warning or worse."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.name.startswith('calcify.') and record.levelno >= logging.WARNING
    ]
