"""What the store tests share about the account on the test server."""

from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import httpx2

from calcify.model.config import CalDavConfig
from tests.support.caldav import CalDavAccount, CalDavServerError
from tests.support.caldav_client import NAMESPACES, calendar_home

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
