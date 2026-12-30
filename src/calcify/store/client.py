"""The HTTP client, and the requests it sends, with their answers checked and parsed."""

from collections.abc import AsyncGenerator, Awaitable, Callable, Generator, Sequence
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

from caldav.aio import AsyncDAVClient
from caldav.lib.error import DAVError, parse_preconditions
from caldav.response import DAVResponse

from calcify.model.config import CalDavConfig
from calcify.model.ports import StoreError

REQUEST_TIMEOUT = 30
"""Seconds allowed for each HTTP request."""

DAV = '{DAV:}'
CALDAV = '{urn:ietf:params:xml:ns:caldav}'


class AnswerError(StoreError):
    """A request that gave no usable answer. `status` is None when the server didn't answer with one.

    `preconditions` holds the tags in the `DAV:error` body, if it sent one.
    """

    def __init__(self, message: str, status: int | None, preconditions: Sequence[str] = ()):
        super().__init__(message)
        self.status = status
        self.preconditions = tuple(preconditions)


class GarbledAnswer(StoreError):
    """An answer whose body isn't well-formed XML."""


@dataclass(frozen=True, slots=True)
class Entry:
    """One `response` of a multistatus."""

    href: str
    """Exactly as the server wrote it, for requests."""
    key: str
    """The decoded path, only for matching. It can't be turned back into an href."""
    status: int | None
    props: dict[str, ElementTree.Element]
    """The properties the server has, by tag."""


@dataclass(frozen=True, slots=True)
class Answer:
    url: str
    """The URL that answered, which the hrefs are relative to."""
    entries: tuple[Entry, ...]
    sync_token: str | None


@asynccontextmanager
async def connect(config: CalDavConfig) -> AsyncGenerator[AsyncDAVClient]:
    """A client for the account. It sends nothing until the first request, and closes its connections on exit."""
    async with AsyncDAVClient(
        url=config.url,
        username=config.username,
        password=config.password,
        timeout=REQUEST_TIMEOUT,
        enable_rfc6764=False,
    ) as client:
        yield client


def _status(line: str) -> int | None:
    """The code in a status line such as `HTTP/1.1 200 OK`."""
    match line.split():
        case [_, code, *_] if code.isdigit():
            return int(code)
        case _:
            return None


def href_key(href: str) -> str:
    """The key that two spellings of one href share."""
    return unquote(urlsplit(href).path)


def _entry(response: ElementTree.Element) -> Entry:
    href = response.findtext(f'{DAV}href', '')
    props = {
        prop.tag: prop
        for propstat in response.findall(f'{DAV}propstat')
        if _status(propstat.findtext(f'{DAV}status', '')) == 200
        for prop in propstat.findall(f'{DAV}prop/*')
    }
    return Entry(href, href_key(href), _status(response.findtext(f'{DAV}status', '')), props)


async def propfind(client: AsyncDAVClient, url: str, body: str, depth: int) -> Answer:
    return await _request('PROPFIND', url, lambda: client.propfind(url, body=body, depth=depth))


async def sync_collection(client: AsyncDAVClient, url: str, token: str) -> Answer:
    """A sync report on the collection at `url`, without the objects' text. An empty token asks for everything."""
    return await _request('sync-collection', url, lambda: client.sync_collection(url, token, props=['getetag']))


async def report(client: AsyncDAVClient, url: str, body: str) -> Answer:
    return await _request('REPORT', url, lambda: client.report(url, body=body, depth=None))


async def put_new(client: AsyncDAVClient, url: str, ics: str) -> None:
    """Store `ics` as a new object at `url`. The server refuses if there is one already."""
    await _put(client, url, ics, {'If-None-Match': '*'})


async def put_over(client: AsyncDAVClient, url: str, ics: str, etag: str) -> None:
    """Replace the object at `url` with `ics`. The server refuses if it is not at `etag`."""
    await _put(client, url, ics, {'If-Match': etag})


async def _put(client: AsyncDAVClient, url: str, ics: str, condition: dict[str, str]) -> None:
    headers = {'Content-Type': 'text/calendar; charset=utf-8'} | condition
    await _write('PUT', url, lambda: client.put(url, ics, headers))


async def delete_object(client: AsyncDAVClient, url: str, etag: str) -> None:
    """Delete the object at `url`. The server refuses if it is not at `etag`."""
    await _write('DELETE', url, lambda: client.delete(url, {'If-Match': etag}))


def _what(method: str, url: str) -> str:
    """How a message names a request."""
    # Only the path goes in messages: a configured URL can carry a password.
    return f'{method} {urlsplit(url).path}'


def _check_status(what: str, response: DAVResponse, expected: Sequence[int]) -> None:
    if response.status not in expected:
        raise AnswerError(f'{what} gave HTTP {response.status}', response.status, parse_preconditions(response.raw))


@contextmanager
def _failures(what: str) -> Generator[None]:
    """Raise whatever goes wrong inside as a `StoreError`."""
    try:
        yield
    except StoreError:
        raise
    except SyntaxError as error:  # ElementTree's and lxml's parse errors both are
        raise GarbledAnswer(f'{what} gave malformed XML') from error
    except Exception as error:  # python-caldav lets unrelated types through
        status, preconditions = (error.status, error.preconditions) if isinstance(error, DAVError) else (None, [])
        raise AnswerError(f'{what} failed: {type(error).__name__}', status, preconditions) from error


async def _write(method: str, url: str, send: Callable[[], Awaitable[DAVResponse]]) -> None:
    """Send one write. Anything but success raises `StoreError`."""
    what = _what(method, url)
    with _failures(what):
        _check_status(what, await send(), (200, 201, 204))


async def _request(method: str, url: str, send: Callable[[], Awaitable[DAVResponse]]) -> Answer:
    """Send one request. Anything but a well-formed multistatus with status 207 raises `StoreError`."""
    what = _what(method, url)
    with _failures(what):
        response = await send()
        _check_status(what, response, (207,))
        root = ElementTree.fromstring(response.raw)
        entries = tuple(_entry(element) for element in root.findall(f'{DAV}response'))
    if root.tag != f'{DAV}multistatus':
        raise AnswerError(f'{what} gave something other than a multistatus', response.status)
    return Answer(
        url=str(response.redirected_to or url),
        entries=entries,
        sync_token=root.findtext(f'{DAV}sync-token'),
    )
