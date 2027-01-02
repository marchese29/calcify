"""The test CalDAV server, driven over plain HTTP as another client would.

A request the server refuses raises `CalDavServerError`, so that a broken server never looks like a failed assertion.
"""

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

import httpx2

from tests.support.caldav import CalDavAccount, CalDavServerError

DAV = '{DAV:}'
CALDAV = '{urn:ietf:params:xml:ns:caldav}'
NAMESPACES = 'xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"'


def dav_client(account: CalDavAccount) -> httpx2.Client:
    return httpx2.Client(base_url=account.url, auth=(account.username, account.password), trust_env=False)


def _refused(response: httpx2.Response) -> CalDavServerError:
    _ = response.read()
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


def _principal(client: httpx2.Client) -> str:
    """The URL of the account's principal."""
    start = str(client.base_url)
    found = propfind(client, start, '<d:current-user-principal/>')
    return urljoin(start, _href(found, f'{DAV}current-user-principal'))


def calendar_home(client: httpx2.Client) -> str:
    """Discovery from the account's URL: the principal, then its calendar home."""
    principal = _principal(client)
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


def share_calendar(owner: httpx2.Client, url: str, other: httpx2.Client) -> None:
    """Let `other`'s account read and write the calendar at `url`, by WebDAV ACL. Radicale has no ACL."""
    principal = urlsplit(_principal(other)).path
    body = f"""<d:acl {NAMESPACES}><d:ace>
        <d:principal><d:href>{principal}</d:href></d:principal>
        <d:grant><d:privilege><d:read/></d:privilege><d:privilege><d:write/></d:privilege></d:grant>
    </d:ace></d:acl>"""
    _ = checked(owner.request('ACL', url, content=body))


def put_object(client: httpx2.Client, url: str, lines: list[str]) -> None:
    """Store a calendar object holding `lines`, new or replacing."""
    _put(client, url, ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//calcify//tests//EN', *lines, 'END:VCALENDAR'])


def _put(client: httpx2.Client, url: str, lines: list[str]) -> None:
    """Store the calendar object that `lines` are the whole of."""
    response = client.put(url, content='\r\n'.join([*lines, '']), headers={'Content-Type': 'text/calendar'})
    if not response.is_success:
        raise _refused(response)


def vtodo(uid: str, *lines: str) -> list[str]:
    """The lines of a task with this UID, for `put_object`."""
    return ['BEGIN:VTODO', f'UID:{uid}', 'DTSTAMP:20261201T000000Z', *lines, 'END:VTODO']


def checked(response: httpx2.Response) -> httpx2.Response:
    if not response.is_success:
        raise _refused(response)
    return response


def _get(client: httpx2.Client, url: str) -> httpx2.Response:
    return checked(client.get(url))


def etag(client: httpx2.Client, url: str) -> str:
    return _get(client, url).headers['ETag']


def _unfolded(text: str) -> list[str]:
    return re.sub(r'\r?\n[ \t]', '', text).splitlines()


def object_lines(client: httpx2.Client, url: str) -> list[str]:
    """The content lines of the object at `url`, unfolded."""
    return _unfolded(_get(client, url).text)


def _own_lines(lines: list[str]) -> Iterator[int]:
    """The index of each property of the object's task or event, not of an alarm or a timezone."""
    open_components: list[str] = []
    for index, line in enumerate(lines):
        match line.split(':', 1):
            case ['BEGIN', component]:
                open_components.append(component)
            case ['END', _]:
                _ = open_components.pop()
            case _ if open_components[1:] in (['VTODO'], ['VEVENT']):
                yield index
            case _:
                pass


def _name(line: str) -> str:
    return re.split('[;:]', line, maxsplit=1)[0]


def todo_properties(lines: list[str]) -> dict[str, str]:
    """The value of each of the task's own properties, by name, without its parameters."""
    return {_name(lines[index]): lines[index].split(':', 1)[1] for index in _own_lines(lines)}


def rewrite_todo(client: httpx2.Client, url: str, changes: Mapping[str, str | None]) -> None:
    """Write the task at `url` again as another client would, with the properties named in `changes` set to their
    values, or removed for `None`. Everything else in the object stays.
    """
    lines = object_lines(client, url)
    replaced = {index for index in _own_lines(lines) if _name(lines[index]) in changes}
    kept = [line for index, line in enumerate(lines) if index not in replaced]
    end = kept.index('END:VTODO')
    added = [f'{name}:{value}' for name, value in changes.items() if value is not None]
    _put(client, url, [*kept[:end], *added, *kept[end:]])


def complete_object(client: httpx2.Client, url: str) -> None:
    """Complete the task at `url` now, by a direct write."""
    now = datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')
    rewrite_todo(client, url, {'STATUS': 'COMPLETED', 'COMPLETED': now})


def reopen_object(client: httpx2.Client, url: str) -> None:
    """Un-complete the task at `url`, by a direct write."""
    rewrite_todo(client, url, {'STATUS': 'NEEDS-ACTION', 'COMPLETED': None})


def _uid(lines: list[str]) -> str:
    """The UID of the object's task or event, not of an alarm inside it.

    Read from the lines, not with `icalendar`, on purpose: these helpers are the tests' own view of the server, and must
    not share a misreading with the library calcify reads and writes with.
    """
    for index in _own_lines(lines):
        match lines[index].split(':', 1):
            case ['UID', uid]:
                return uid
            case _:
                pass
    raise CalDavServerError('an object without a UID:\n' + '\n'.join(lines))


def _object_urls(client: httpx2.Client, calendar: str) -> list[str]:
    found = propfind(client, calendar, '<d:resourcetype/>', depth=1)
    return [
        urljoin(calendar, response.findtext(f'{DAV}href', ''))
        for response in found.iter(f'{DAV}response')
        if response.find(f'.//{DAV}resourcetype/{DAV}collection') is None
    ]


def objects_by_uid(client: httpx2.Client, calendar: str) -> dict[str, str]:
    """The URL of each object in the calendar at `calendar`, by UID."""
    return {_uid(object_lines(client, url)): url for url in _object_urls(client, calendar)}


def lines_by_uid(client: httpx2.Client, calendar: str) -> dict[str, list[str]]:
    """The content lines of each object in the calendar at `calendar`, by UID."""
    body = f"""<c:calendar-query {NAMESPACES}><d:prop><c:calendar-data/></d:prop>
        <c:filter><c:comp-filter name="VCALENDAR"/></c:filter>
    </c:calendar-query>"""
    report = multistatus(client.request('REPORT', calendar, content=body, headers={'Depth': '1'}))
    objects = (
        _unfolded(response.findtext(f'.//{CALDAV}calendar-data', ''))
        for response in report.findall(f'{DAV}response')
        # Stalwart answers 404 for an object deleted while it runs the query, and for a calendar that isn't there.
        if ' 404 ' not in response.findtext(f'{DAV}status', '')
        or urljoin(calendar, response.findtext(f'{DAV}href', '')) == calendar
    )
    return {_uid(lines): lines for lines in objects}


def delete_object(client: httpx2.Client, url: str) -> None:
    response = client.delete(url)
    if not response.is_success:
        raise _refused(response)


@dataclass(frozen=True)
class Calendar:
    name: str
    """The display name."""
    components: list[str]


def calendars(client: httpx2.Client) -> dict[str, Calendar]:
    """The calendars in the calendar home, by path."""
    props = '<d:resourcetype/><d:displayname/><c:supported-calendar-component-set/>'
    found = propfind(client, calendar_home(client), props, depth=1)
    return {
        response.findtext(f'{DAV}href', ''): Calendar(
            response.findtext(f'.//{DAV}displayname', ''),
            [component.get('name', '') for component in response.iter(f'{CALDAV}comp')],
        )
        for response in found.iter(f'{DAV}response')
        if response.find(f'.//{DAV}resourcetype/{CALDAV}calendar') is not None
    }


def rename_calendar(client: httpx2.Client, url: str, name: str) -> None:
    """Change the display name of the calendar at `url`."""
    body = f"""<d:propertyupdate {NAMESPACES}><d:set><d:prop>
        <d:displayname>{name}</d:displayname>
    </d:prop></d:set></d:propertyupdate>"""
    response = client.request('PROPPATCH', url, content=body)
    # A refused property is still a 207, with the refusal in its own status.
    if any(' 200 ' not in (status.text or '') for status in multistatus(response).iter(f'{DAV}status')):
        raise _refused(response)


def delete_calendar(client: httpx2.Client, url: str) -> None:
    response = client.delete(url)
    # A 207 here means that something in the calendar could not be deleted.
    if response.status_code not in (200, 204):
        raise _refused(response)


def sync(client: httpx2.Client, calendar: str, token: str) -> tuple[dict[str, str], str]:
    """What a `sync-collection` report names since `token`, and the next token. An empty token asks for everything.

    The dict gives each object's `getetag` by path, or '' for an object that is gone.
    """
    body = f"""<d:sync-collection {NAMESPACES}>
        <d:sync-token>{token}</d:sync-token><d:sync-level>1</d:sync-level><d:prop><d:getetag/></d:prop>
    </d:sync-collection>"""
    report = multistatus(client.request('REPORT', calendar, content=body))
    etags = {
        response.findtext(f'{DAV}href', ''): response.findtext(f'.//{DAV}getetag', '')
        for response in report.findall(f'{DAV}response')
    }
    return etags, report.findtext(f'{DAV}sync-token', '')
