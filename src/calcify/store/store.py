"""The store: finds the account's task lists, loads their tasks, syncs what changed and writes tasks."""

import hashlib
import logging
import secrets
from collections.abc import AsyncGenerator, Callable, Generator, Mapping, Sequence, Set
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from itertools import batched
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

from caldav.aio import AsyncDAVClient

from calcify import codec
from calcify.codec import NoTask, UnreadableTask, decode
from calcify.model.config import CalDavConfig
from calcify.model.ports import Conflict, DeltaSync, FullSync, NotFound, StoreError, SyncToken
from calcify.model.tasks import ETag, ListId, Task, TaskList, TaskUid
from calcify.store.client import (
    CALDAV,
    DAV,
    AnswerError,
    Entry,
    GarbledAnswer,
    connect,
    delete_object,
    href_key,
    propfind,
    put_new,
    put_over,
    report,
    sync_collection,
)

_log = logging.getLogger(__name__)

_MULTIGET_SIZE = 100

_ETAG = f'{DAV}getetag'
_TEXT = f'{CALDAV}calendar-data'


def _propfind_body(*props: str) -> str:
    namespaces = 'xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"'
    return f'<d:propfind {namespaces}><d:prop>{"".join(props)}</d:prop></d:propfind>'


def _multiget_body(hrefs: Sequence[str], tags: Sequence[str]) -> str:
    multiget = ElementTree.Element(f'{CALDAV}calendar-multiget')
    prop = ElementTree.SubElement(multiget, f'{DAV}prop')
    for tag in tags:
        _ = ElementTree.SubElement(prop, tag)
    for href in hrefs:
        ElementTree.SubElement(multiget, f'{DAV}href').text = href
    return ElementTree.tostring(multiget, encoding='unicode')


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


def _prop_text(href: str, entry: Entry, tag: str) -> str:
    """The text of a property that the answer for the object at `href` must hold."""
    prop = entry.props.get(tag)
    if prop is None or not prop.text:
        raise StoreError(f'the server gave an unusable answer for {href}')
    return prop.text


def _refuses_token(error: AnswerError) -> bool:
    """Whether a sync report failed because the server won't take the token, so that everything must be loaded again."""
    if f'{DAV}valid-sync-token' in error.preconditions:
        return True
    return error.status is not None and 400 <= error.status < 500 and error.status not in (401, 429)


def _stale(task: Task) -> Conflict:
    return Conflict(f'task {task.uid!r} is not at ETag {task.etag!r}')


@contextmanager
def _refusal_as_conflict(task: Task) -> Generator[None]:
    """Raise the server's refusal of a write made with `If-Match` as a `Conflict`."""
    try:
        yield
    except AnswerError as error:
        if error.status in (404, 412):
            raise _stale(task) from error
        raise


@dataclass(frozen=True, slots=True)
class _Changes:
    """What a sync report says happened since a token."""

    hrefs: Mapping[str, str]
    """The href of every object added or changed, by key."""
    deleted: Set[str]
    """The keys of the objects that are gone."""
    server_token: str
    """The server's token for the state after these changes."""


@dataclass(frozen=True, slots=True)
class _Object:
    etag: ETag
    ics: str


@dataclass(frozen=True, slots=True)
class _Record:
    """What the store holds about a list it has returned."""

    token: SyncToken
    """The store's own, as the caller got it."""
    server_token: str
    uids: Mapping[str, TaskUid]
    """The UID of every task in the list as of the token, by its href's key. Writes leave it alone."""
    created: dict[TaskUid, str] = field(default_factory=dict[TaskUid, str])
    """The href of each object created since the token and not deleted. A sync report may leave one out once it is
    gone (Stalwart does), so the next sync checks them."""


@dataclass(frozen=True, slots=True)
class CalDavStore:
    client: AsyncDAVClient
    config: CalDavConfig
    timezone: ZoneInfo
    now: Callable[[], datetime]
    _urls: dict[ListId, str] = field(default_factory=dict[ListId, str], init=False)
    """The URL of each task list the last discovery found."""
    _unknown_names: set[str] = field(default_factory=set[str], init=False)
    """The names in the config that the last discovery found no list for, so that each is warned about once."""
    _records: dict[ListId, _Record] = field(default_factory=dict[ListId, _Record], init=False)
    _hrefs: dict[ListId, dict[TaskUid, str]] = field(default_factory=dict[ListId, dict[TaskUid, str]], init=False)
    """The href of every task returned and not deleted since, for writes."""

    async def lists(self) -> tuple[TaskList, ...]:
        """The task lists the config chooses. Collections that can't hold tasks are never among them."""
        principal = await self._linked_url(
            str(self.client.url), f'{DAV}current-user-principal', '<d:current-user-principal/>'
        )
        home = await self._linked_url(principal, f'{CALDAV}calendar-home-set', '<c:calendar-home-set/>')
        body = _propfind_body('<d:resourcetype/>', '<d:displayname/>', '<c:supported-calendar-component-set/>')
        found = await propfind(self.client, home, body, depth=1)
        calendars = [entry for entry in found.entries if _is_calendar(entry)]

        holding_tasks = [entry for entry in calendars if _holds_tasks(entry)]
        if only := set(self.config.only_lists):
            setting, unknown = 'only_lists', only - {_list_id(entry.href) for entry in holding_tasks}
            managed = [entry for entry in holding_tasks if _list_id(entry.href) in only]
        else:
            excluded = set(self.config.exclude_lists)
            # A calendar of events is not unknown here: leaving it out is what was asked.
            setting, unknown = 'exclude_lists', excluded - {_list_id(entry.href) for entry in calendars}
            managed = [entry for entry in holding_tasks if _list_id(entry.href) not in excluded]
        for name in sorted(unknown - self._unknown_names):
            _log.warning('%s names %r, which is no task list on the account', setting, name)
        self._unknown_names.clear()
        self._unknown_names.update(unknown)
        urls = {_list_id(entry.href): urljoin(found.url, entry.href) for entry in managed}
        self._urls.clear()
        self._urls.update(urls)
        return tuple(_task_list(entry) for entry in managed)

    async def load(self, list_id: ListId) -> FullSync:
        """Every task in the list."""
        url = await self._list_url(list_id)
        everything = await self._changes(url, '')
        tasks = await self._tasks(list_id, url, everything.hrefs)
        uids = {key: task.uid for key, task in tasks.items()}
        self._hrefs[list_id] = {task.uid: everything.hrefs[key] for key, task in tasks.items()}
        return FullSync(tuple(tasks.values()), self._record(list_id, everything.server_token, uids))

    async def sync(self, list_id: ListId, token: SyncToken) -> FullSync | DeltaSync:
        """What changed in the list since `token`.

        Everything in it, if `token` isn't the latest this store gave for the list or the server refuses its own.
        """
        record = self._records.get(list_id)
        if record is None or record.token != token:
            return await self.load(list_id)
        url = await self._list_url(list_id)
        try:
            changes = await self._changes(url, record.server_token)
        except AnswerError as error:
            if not _refuses_token(error):
                raise
            return await self.load(list_id)
        # What the caller knows includes what it created since the token, which is checked even if the report is silent.
        created = {href_key(href): (uid, href) for uid, href in record.created.items()}
        known = dict(record.uids) | {key: uid for key, (uid, _) in created.items()}
        unreported = {key: href for key, (_, href) in created.items() if key not in changes.deleted}
        checked = unreported | dict(changes.hrefs)
        tasks = await self._tasks(list_id, url, checked)

        # An object that was checked keeps a UID only if it still reads as a task.
        uids = {key: uid for key, uid in known.items() if key not in checked and key not in changes.deleted} | {
            key: task.uid for key, task in tasks.items()
        }
        removed = set(known.values()) - set(uids.values())
        hrefs = self._hrefs[list_id]
        for uid in removed:
            _ = hrefs.pop(uid, None)
        hrefs |= {task.uid: checked[key] for key, task in tasks.items()}
        return DeltaSync(tuple(tasks.values()), tuple(removed), self._record(list_id, changes.server_token, uids))

    async def create(self, task: Task) -> Task:
        """Store a new task, and return it as the server holds it. `task.etag` is ignored."""
        ics = codec.create(task, now=self.now(), timezone=self.timezone)
        url = await self._writable_list_url(task.list_id)
        if task.uid in self._hrefs.get(task.list_id, {}):
            raise Conflict(f'task {task.uid!r} already exists')
        # A hash, so that no UID makes a path the server refuses, and a second create of one is refused.
        target = f'{url.rstrip("/")}/{hashlib.sha256(task.uid.encode()).hexdigest()}.ics'
        try:
            await put_new(self.client, target, ics)
        except AnswerError as error:
            if error.status in (404, 412) or f'{CALDAV}no-uid-conflict' in error.preconditions:
                raise Conflict(f'the server refused to create task {task.uid!r}') from error
            raise
        href = urlsplit(target).path
        if (record := self._records.get(task.list_id)) is not None:
            record.created[task.uid] = href  # before the read-back, so that the next sync reports it if that fails
        created = await self._read_back(task.list_id, url, href)
        self._hrefs.setdefault(task.list_id, {})[task.uid] = href
        return created

    async def update(self, task: Task) -> Task:
        """Rewrite the task, if it is still at `task.etag`, and return it as the server holds it.

        Only the fields calcify models change, on the object as the server holds it now. The
        exception: a new status removes `PERCENT-COMPLETE` (see `codec.update`).
        """
        url = await self._writable_list_url(task.list_id)
        href = self._held_href(task)
        current = (await self._objects(task.list_id, url, (href,))).get(href)
        if current is None or current.etag != task.etag:
            raise _stale(task)
        try:
            ics = codec.update(current.ics, task, now=self.now(), timezone=self.timezone)
        except UnreadableTask as error:
            raise StoreError(f'the task at {href} could not be read') from error
        with _refusal_as_conflict(task):
            await put_over(self.client, urljoin(url, href), ics, task.etag)
        return await self._read_back(task.list_id, url, href)

    async def delete(self, task: Task) -> None:
        """Delete the task, if it is still at `task.etag`."""
        url = await self._writable_list_url(task.list_id)
        href = self._held_href(task)
        with _refusal_as_conflict(task):
            await delete_object(self.client, urljoin(url, href), task.etag)
        del self._hrefs[task.list_id][task.uid]
        if (record := self._records.get(task.list_id)) is not None:
            _ = record.created.pop(task.uid, None)

    def _held_href(self, task: Task) -> str:
        """The href to write the task at. To the store, a task it holds none for is gone."""
        if (href := self._hrefs.get(task.list_id, {}).get(task.uid)) is None:
            raise Conflict(f'task {task.uid!r} is gone')
        return href

    async def _read_back(self, list_id: ListId, url: str, href: str) -> Task:
        """The task just written at `href`, read as a load reads it."""
        tasks = await self._tasks(list_id, url, {href_key(href): href})
        if (task := tasks.get(href_key(href))) is None:
            raise StoreError(f'the task written at {href} could not be read back')
        return task

    def _record(self, list_id: ListId, server_token: str, uids: Mapping[str, TaskUid]) -> SyncToken:
        """Replace what is held about the list, and return the caller's new token."""
        token = secrets.token_hex()
        self._records[list_id] = _Record(token, server_token, uids)
        return token

    async def _linked_url(self, url: str, tag: str, prop: str) -> str:
        """The URL that the property `tag` of `url` points to."""
        answer = await propfind(self.client, url, _propfind_body(prop), depth=0)
        name = tag.rpartition('}')[2]
        for entry in answer.entries:
            if (found := entry.props.get(tag)) is not None and (href := found.findtext(f'{DAV}href')):
                try:
                    return urljoin(answer.url, href)
                except ValueError as error:
                    raise StoreError(f'the server gave an unusable {name}') from error
        raise StoreError(f'the server gave no {name}')

    async def _managed_url(self, list_id: ListId) -> str | None:
        """The URL of the list, or None if the store manages none by that id."""
        if list_id not in self._urls:
            _ = await self.lists()
        return self._urls.get(list_id)

    async def _list_url(self, list_id: ListId) -> str:
        """The URL of the list, for a read."""
        if (url := await self._managed_url(list_id)) is None:
            raise StoreError(f'there is no task list {list_id!r}')
        return url

    async def _writable_list_url(self, list_id: ListId) -> str:
        """A write to a list the store does not manage is `NotFound`, where a read is `StoreError`."""
        if (url := await self._managed_url(list_id)) is None:
            raise NotFound(f'there is no task list {list_id!r}')
        return url

    async def _changes(self, url: str, token: str) -> _Changes:
        """What happened in the list at `url` since the server's `token`. An empty token gives everything in it."""
        list_key = href_key(url).rstrip('/')
        hrefs: dict[str, str] = {}
        deleted: set[str] = set()
        while True:
            page = await sync_collection(self.client, url, token)
            truncated = any(entry.status == 507 for entry in page.entries)
            if not page.sync_token or (truncated and page.sync_token == token):
                raise StoreError(f'the sync report on {urlsplit(url).path} gave no new token')
            token = page.sync_token
            for entry in page.entries:
                if entry.status == 507:  # the truncation marker, whatever its href
                    continue
                if entry.key.rstrip('/') == list_key:  # Stalwart names the list itself
                    continue
                if entry.status == 404:
                    _ = hrefs.pop(entry.key, None)
                    deleted.add(entry.key)
                else:
                    hrefs[entry.key] = entry.href
                    deleted.discard(entry.key)
            if not truncated:
                return _Changes(hrefs, deleted, token)

    async def _tasks(self, list_id: ListId, url: str, hrefs: Mapping[str, str]) -> dict[str, Task]:
        """The tasks at `hrefs`, by key. What is gone, unreadable or not a task is left out."""
        objects: dict[str, _Object] = {}
        for batch in batched(hrefs.values(), _MULTIGET_SIZE):
            objects |= await self._objects(list_id, url, batch)

        tasks: dict[str, Task] = {}
        for key, href in hrefs.items():
            if href not in objects:
                continue
            obj = objects[href]
            try:
                tasks[key] = decode(obj.ics, list_id=list_id, etag=obj.etag, timezone=self.timezone)
            except NoTask:
                pass  # an event, in a list that takes both
            except UnreadableTask as error:
                _log.warning('list %r: left out %s: %s', list_id, href, error)
        return tasks

    async def _objects(self, list_id: ListId, url: str, hrefs: Sequence[str]) -> dict[str, _Object]:
        """Each object that still exists, by href.

        A character XML doesn't allow garbles the whole answer, so a garbled batch is halved until the object with it
        is alone, and that one is left out.
        """
        try:
            entries = await self._multiget(url, hrefs, (_ETAG, _TEXT))
            return {
                href: _Object(_prop_text(href, entry, _ETAG), _prop_text(href, entry, _TEXT))
                for href, entry in entries.items()
            }
        except GarbledAnswer:
            if len(hrefs) > 1:
                middle = len(hrefs) // 2
                first = await self._objects(list_id, url, hrefs[:middle])
                return first | await self._objects(list_id, url, hrefs[middle:])
        # Only if the answer without the text is good is the text the problem, and not the server.
        checked = await self._multiget(url, hrefs, (_ETAG,))
        for href, entry in checked.items():
            _ = _prop_text(href, entry, _ETAG)
        if checked:
            _log.warning('list %r: left out %s: its text makes the answer malformed XML', list_id, hrefs[0])
        return {}

    async def _multiget(self, url: str, hrefs: Sequence[str], tags: Sequence[str]) -> dict[str, Entry]:
        """The answer to asking for `tags`, for each object that still exists, by the href asked for."""
        answer = await report(self.client, url, _multiget_body(hrefs, tags))
        entries = {entry.key: entry for entry in answer.entries}
        found: dict[str, Entry] = {}
        for href in hrefs:
            entry = entries.get(href_key(href))
            if entry is None:
                raise StoreError(f'the server gave no answer for {href}')
            if entry.status == 404:
                continue
            if entry.status not in (None, 200):
                raise StoreError(f'the server gave an unusable answer for {href}')
            found[href] = entry
        return found


def _utc_now() -> datetime:
    return datetime.now(UTC)


@asynccontextmanager
async def open_store(
    config: CalDavConfig, timezone: ZoneInfo, *, now: Callable[[], datetime] = _utc_now
) -> AsyncGenerator[CalDavStore]:
    """A store for the account. Entering sends no request, so an unreachable server shows up in the first call."""
    async with connect(config) as client:
        yield CalDavStore(client, config, timezone, now)
