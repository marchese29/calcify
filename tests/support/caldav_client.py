"""The test CalDAV server, driven over plain HTTP as another client would.

A request the server refuses raises `CalDavServerError`, so that a broken server never looks like a failed assertion.
"""

from urllib.parse import urljoin
from xml.etree import ElementTree

import httpx2

from tests.support.caldav import CalDavAccount, CalDavServerError

DAV = '{DAV:}'
CALDAV = '{urn:ietf:params:xml:ns:caldav}'
NAMESPACES = 'xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"'


def dav_client(account: CalDavAccount) -> httpx2.Client:
    return httpx2.Client(base_url=account.url, auth=(account.username, account.password), trust_env=False)


def _refused(response: httpx2.Response) -> CalDavServerError:
    request = response.request
    return CalDavServerError(f'{request.method} {request.url} gave {response.status_code}:\n{response.text}')


def multistatus(response: httpx2.Response) -> ElementTree.Element:
    if response.status_code != 207:
        raise _refused(response)
    return ElementTree.fromstring(response.content)


def propfind(client: httpx2.Client, url: str, prop: str, depth: int = 0) -> ElementTree.Element:
    body = f'<d:propfind {NAMESPACES}><d:prop>{prop}</d:prop></d:propfind>'
    return multistatus(client.request('PROPFIND', url, content=body, headers={'Depth': str(depth)}))


def _href(element: ElementTree.Element, path: str) -> str:
    href = element.findtext(f'.//{path}/{DAV}href')
    if not href:
        raise CalDavServerError(f'no href for {path} in:\n{ElementTree.tostring(element, encoding="unicode")}')
    return href


def calendar_home(client: httpx2.Client) -> str:
    """Discovery from the account's URL: the principal, then its calendar home."""
    start = str(client.base_url)
    found = propfind(client, start, '<d:current-user-principal/>')
    principal = urljoin(start, _href(found, f'{DAV}current-user-principal'))
    found = propfind(client, principal, '<c:calendar-home-set/>')
    return urljoin(principal, _href(found, f'{CALDAV}calendar-home-set'))


def make_calendar(client: httpx2.Client, segment: str, component: str = 'VTODO', name: str | None = None) -> str:
    """Make a calendar that holds only `component`, and return its URL. `name` is its display name."""
    url = urljoin(calendar_home(client), f'{segment}/')
    display_name = '' if name is None else f'<d:displayname>{name}</d:displayname>'
    body = f"""<c:mkcalendar {NAMESPACES}><d:set><d:prop>{display_name}
        <c:supported-calendar-component-set><c:comp name="{component}"/></c:supported-calendar-component-set>
    </d:prop></d:set></c:mkcalendar>"""
    response = client.request('MKCALENDAR', url, content=body)
    if response.status_code != 201:
        raise _refused(response)
    return url


def put_object(client: httpx2.Client, url: str, lines: list[str]) -> None:
    """Store a calendar object holding `lines`, new or replacing."""
    ics = '\r\n'.join(['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//calcify//tests//EN', *lines, 'END:VCALENDAR', ''])
    response = client.put(url, content=ics, headers={'Content-Type': 'text/calendar'})
    if not response.is_success:
        raise _refused(response)


def etag(client: httpx2.Client, url: str) -> str:
    response = client.get(url)
    if not response.is_success:
        raise _refused(response)
    return response.headers['ETag']


def delete_object(client: httpx2.Client, url: str) -> None:
    response = client.delete(url)
    if not response.is_success:
        raise _refused(response)
