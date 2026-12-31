"""A JMAP event stream, read over HTTP. The one timing rule here is the limit on opening."""

import asyncio
from collections.abc import AsyncGenerator, Generator
from contextlib import aclosing, asynccontextmanager, contextmanager
from typing import Literal

import httpx2
from pydantic import BaseModel, Field, ValidationError

_OPEN_SECONDS = 30
_MAX_REDIRECTS = 5
_TYPES = 'Calendar,CalendarEvent'
_PING_SECONDS = 30

type EventName = Literal['state', 'ping']


class JmapStreamError(Exception):
    """The stream could not be opened, or broke. The text is fit for the log."""


class _Session(BaseModel):
    """The part of the session resource that is used."""

    event_source_url: str = Field(alias='eventSourceUrl')


@contextmanager
def _failures() -> Generator[None]:
    """Raise the HTTP and URL errors that opening and reading share as ``JmapStreamError``."""
    try:
        yield
    # ``InvalidURL`` is not an ``HTTPError``, and ``ValueError`` is what parsing a URL can also raise.
    except (httpx2.HTTPError, httpx2.InvalidURL, ValueError) as error:
        raise JmapStreamError(f'{type(error).__name__}: {error}') from error


def _on_origin(base: httpx2.URL, reference: str) -> httpx2.URL:
    """The path and query that ``reference`` names from ``base``, on the scheme, host and port of ``base``."""
    return base.copy_with(raw_path=base.join(reference).raw_path)


async def _get(client: httpx2.AsyncClient, url: httpx2.URL) -> httpx2.Response:
    """The 200 answer to a GET, its body unread. Redirects are followed, but never off the origin of ``url``."""
    for _ in range(_MAX_REDIRECTS + 1):
        response = await client.send(client.build_request('GET', url), stream=True)
        if not response.has_redirect_location:
            if response.status_code != 200:
                raise JmapStreamError(f'GET {url.path} gave {response.status_code}')
            return response
        await response.aclose()
        url = _on_origin(url, response.headers['Location'])
    raise JmapStreamError(f'more than {_MAX_REDIRECTS} redirects, the last to {url.path}')


async def _open(client: httpx2.AsyncClient, url: httpx2.URL) -> httpx2.Response:
    """Read the session resource at ``url`` and return the answer that is the event stream."""
    answer = await _get(client, url)
    body = await answer.aread()
    try:
        session = _Session.model_validate_json(body)
    except ValidationError as error:
        raise JmapStreamError('the session resource is not JSON with an eventSourceUrl') from error
    template = (
        session.event_source_url.replace('{types}', _TYPES)
        .replace('{closeafter}', 'no')
        .replace('{ping}', str(_PING_SECONDS))
    )
    stream = await _get(client, _on_origin(answer.url, template))
    content_type = stream.headers.get('Content-Type', '')
    if content_type.partition(';')[0].strip().lower() != 'text/event-stream':
        raise JmapStreamError(f'the event stream has the content type {content_type!r}')
    return stream


async def _events(stream: httpx2.Response) -> AsyncGenerator[EventName]:
    with _failures():
        async for event in httpx2.EventSource(stream):
            match event.event:
                case 'state' | 'ping' as name:
                    yield name
                case _:
                    pass


@asynccontextmanager
async def open_jmap_stream(url: str, username: str, password: str) -> AsyncGenerator[AsyncGenerator[EventName]]:
    """Open the event stream of the session resource at ``url``, and close it when the block ends.

    The block is given the name of each ``state`` and ``ping`` event, until the server ends the stream. It may wait any
    time for one. Opening and reading raise ``JmapStreamError``.
    """
    # No limit of the client's own: an open stream may be silent for any time.
    async with httpx2.AsyncClient(auth=(username, password), timeout=None) as client:
        with _failures():
            try:
                async with asyncio.timeout(_OPEN_SECONDS):
                    stream = await _open(client, httpx2.URL(url))
            except TimeoutError as error:
                raise JmapStreamError(f'the stream did not open within {_OPEN_SECONDS} seconds') from error
        async with aclosing(_events(stream)) as events:
            yield events
