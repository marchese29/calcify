"""The store: finds the account's task lists."""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from urllib.parse import unquote, urljoin, urlsplit
from zoneinfo import ZoneInfo

from caldav.aio import AsyncDAVClient

from calcify.model.config import CalDavConfig
from calcify.model.ports import StoreError
from calcify.model.tasks import ListId, TaskList
from calcify.store.client import CALDAV, DAV, Entry, connect, request

_log = logging.getLogger(__name__)


def _propfind_body(*props: str) -> str:
    namespaces = 'xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"'
    return f'<d:propfind {namespaces}><d:prop>{"".join(props)}</d:prop></d:propfind>'


def _list_id(href: str) -> ListId:
    # Split before decoding, so that a `%2F` stays part of the segment.
    return unquote(urlsplit(href).path.rstrip('/').rsplit('/', 1)[-1])


def _is_calendar(entry: Entry) -> bool:
    resource_type = entry.props.get(f'{DAV}resourcetype')
    return resource_type is not None and resource_type.find(f'{CALDAV}calendar') is not None


def _holds_tasks(entry: Entry) -> bool:
    components = entry.props.get(f'{CALDAV}supported-calendar-component-set')
    # Without the property, everything is allowed.
    return components is None or any(component.get('name') == 'VTODO' for component in components)


def _task_list(entry: Entry) -> TaskList:
    list_id = _list_id(entry.href)
    name = entry.props.get(f'{DAV}displayname')
    return TaskList(list_id, list_id if name is None or not name.text else name.text)


@dataclass(frozen=True, slots=True)
class CalDavStore:
    client: AsyncDAVClient
    config: CalDavConfig

    async def lists(self) -> tuple[TaskList, ...]:
        """Every task list, without excluded lists and collections that can't hold tasks."""
        principal = await self._linked_url(
            str(self.client.url), f'{DAV}current-user-principal', '<d:current-user-principal/>'
        )
        home = await self._linked_url(principal, f'{CALDAV}calendar-home-set', '<c:calendar-home-set/>')
        body = _propfind_body('<d:resourcetype/>', '<d:displayname/>', '<c:supported-calendar-component-set/>')
        found = await request(self.client, home, body, depth=1)
        calendars = [entry for entry in found.entries if _is_calendar(entry)]

        excluded = set(self.config.exclude_lists)
        for unknown in sorted(excluded - {_list_id(entry.href) for entry in calendars}):
            _log.warning('exclude_lists names %r, which is no list on the account', unknown)
        task_lists = (_task_list(entry) for entry in calendars if _holds_tasks(entry))
        return tuple(task_list for task_list in task_lists if task_list.id not in excluded)

    async def _linked_url(self, url: str, tag: str, prop: str) -> str:
        """The URL that the property `tag` of `url` points to."""
        answer = await request(self.client, url, _propfind_body(prop), depth=0)
        name = tag.rpartition('}')[2]
        for entry in answer.entries:
            if (found := entry.props.get(tag)) is not None and (href := found.findtext(f'{DAV}href')):
                try:
                    return urljoin(answer.url, href)
                except ValueError as error:
                    raise StoreError(f'the server gave an unusable {name}') from error
        raise StoreError(f'the server gave no {name}')


@asynccontextmanager
async def open_store(config: CalDavConfig, timezone: ZoneInfo) -> AsyncGenerator[CalDavStore]:
    """A store for the account. Entering sends no request, so an unreachable server shows up in the first call."""
    async with connect(config) as client:
        yield CalDavStore(client, config)
