"""Reading a JMAP event stream, from a small local server, and from a transport on the virtual clock."""

import asyncio
import base64
import json
import logging
import traceback
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlsplit

import httpx2
import pytest

from calcify.sources.jmap_stream import EventName, JmapStreamError, open_jmap_stream
from tests.support.process import free_port
from tests.support.virtual_time import VirtualTimeLoop

LIMIT = 10
"""Seconds, to bound a failure."""

USERNAME = 'dana@calcify.test'
PASSWORD = 'very-secret-app-password'
AUTHORIZATION = f'Basic {base64.b64encode(f"{USERNAME}:{PASSWORD}".encode()).decode()}'
TEMPLATE = '/events/?types={types}&closeafter={closeafter}&ping={ping}'
EVENT_STREAM = 'text/event-stream'


@dataclass(frozen=True)
class Request:
    target: str
    """The path and query."""
    headers: dict[str, str]


type Answer = Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]]


def head(status: int, **headers: str) -> bytes:
    lines = [f'HTTP/1.1 {status} Status', *(f'{name.replace("_", "-")}: {value}' for name, value in headers.items())]
    return '\r\n'.join([*lines, '', '']).encode()


def reply(status: int = 200, body: str = '', content_type: str = 'application/json', **headers: str) -> Answer:
    """A whole answer."""

    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        length = str(len(body.encode()))
        writer.write(head(status, Content_Type=content_type, Content_Length=length, **headers) + body.encode())

    return answer


def redirect(location: str) -> Answer:
    return reply(307, Location=location)


def session(event_source_url: str = TEMPLATE) -> Answer:
    return reply(body=json.dumps({'eventSourceUrl': event_source_url, 'capabilities': {}}))


def stream(*chunks: str, then: str = 'end', content_type: str = EVENT_STREAM) -> Answer:
    """An event stream that sends `chunks`, each arriving on its own, and then ends, breaks or stays open."""

    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        writer.write(head(200, Content_Type=content_type, Transfer_Encoding='chunked'))
        for chunk in chunks:
            data = chunk.encode()
            writer.write(f'{len(data):x}\r\n'.encode() + data + b'\r\n')
            await writer.drain()
        match then:
            case 'end':
                writer.write(b'0\r\n\r\n')
            case 'break':
                writer.close()
            case _:
                _ = await reader.read()

    return answer


async def never(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
    _ = await reader.read()


@dataclass
class Server:
    """Answers each request by its path."""

    answers: dict[str, Answer]
    url: str = ''
    requests: list[Request] = field(default_factory=list[Request])
    connections: int = 0
    closed: asyncio.Event = field(default_factory=asyncio.Event)
    """Set while no connection is open."""

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.connections += 1
        self.closed.clear()
        try:
            while request_line := await reader.readline():
                headers: dict[str, str] = {}
                while line := (await reader.readline()).decode().strip():
                    name, _, value = line.partition(':')
                    headers[name.lower()] = value.strip()
                target = request_line.decode().split()[1]
                self.requests.append(Request(target, headers))
                await self.answers[urlsplit(target).path](reader, writer)
                if writer.is_closing():
                    break
                await writer.drain()
        finally:
            writer.close()
            self.connections -= 1
            if not self.connections:
                self.closed.set()


@asynccontextmanager
async def serving(answers: dict[str, Answer]) -> AsyncGenerator[Server]:
    server = Server(answers)
    listening = await asyncio.start_server(server.handle, '127.0.0.1', 0)
    server.url = f'http://127.0.0.1:{listening.sockets[0].getsockname()[1]}'
    try:
        yield server
    finally:
        listening.close()
        listening.close_clients()
        await listening.wait_closed()


async def read(url: str) -> list[EventName]:
    """Every event of the stream of the session resource at `url`, until the server ends it."""
    async with open_jmap_stream(url, USERNAME, PASSWORD) as events:
        return [event async for event in events]


def run[Result](test: Callable[[], Awaitable[Result]]) -> Result:
    async def bounded() -> Result:
        async with asyncio.timeout(LIMIT):
            return await test()

    return asyncio.run(bounded())


def test_the_session_and_then_the_stream_are_asked_for_with_the_credentials():
    async def test() -> list[Request]:
        async with serving({'/session': session(), '/events/': stream()}) as server:
            _ = await read(f'{server.url}/session')
            return server.requests

    requests = run(test)

    assert [urlsplit(request.target).path for request in requests] == ['/session', '/events/']
    assert [request.headers['authorization'] for request in requests] == [AUTHORIZATION, AUTHORIZATION]
    assert parse_qsl(urlsplit(requests[1].target).query) == [
        ('types', 'Calendar,CalendarEvent'),
        ('closeafter', 'no'),
        ('ping', '30'),
    ]


def test_the_variables_are_filled_in_wherever_they_are_and_other_text_stays():
    async def test() -> str:
        template = '/{ping}/{other}/events?a={types}&literal={}&b={ping}&c={closeafter}'
        async with serving({'/session': session(template), '/30/%7Bother%7D/events': stream()}) as server:
            _ = await read(f'{server.url}/session')
            return server.requests[1].target

    target = urlsplit(run(test))

    assert target.path == '/30/%7Bother%7D/events'
    assert parse_qsl(target.query) == [('a', 'Calendar,CalendarEvent'), ('literal', '{}'), ('b', '30'), ('c', 'no')]


def test_a_session_redirected_to_another_server_is_read_from_the_origin():
    async def test() -> tuple[list[str], list[Request]]:
        async with (
            serving({}) as other,
            serving(
                {
                    '/session': redirect(f'{other.url}/moved'),
                    '/moved': session(f'{other.url}{TEMPLATE}'),
                    '/events/': stream(),
                }
            ) as server,
        ):
            _ = await read(f'{server.url}/session')
            return [urlsplit(request.target).path for request in server.requests], other.requests

    paths, elsewhere = run(test)

    assert paths == ['/session', '/moved', '/events/']
    assert elsewhere == []


def test_a_stream_redirected_to_another_server_is_read_from_the_origin():
    async def test() -> tuple[list[str], list[Request]]:
        async with (
            serving({}) as other,
            serving(
                {
                    '/session': session(f'{other.url}/events/'),
                    '/events/': redirect(f'{other.url}/moved'),
                    '/moved': stream(),
                }
            ) as server,
        ):
            _ = await read(f'{server.url}/session')
            return [urlsplit(request.target).path for request in server.requests], other.requests

    paths, elsewhere = run(test)

    assert paths == ['/session', '/events/', '/moved']
    assert elsewhere == []


def test_a_relative_event_source_url_is_resolved_from_the_url_that_answered():
    async def test() -> None:
        answers = {'/start': redirect('/jmap/session'), '/jmap/session': session('events'), '/jmap/events': stream()}
        async with serving(answers) as server:
            _ = await read(f'{server.url}/start')

    run(test)


def chain(redirects: int) -> dict[str, Answer]:
    """A session resource behind this many redirects."""
    hops = {f'/{hop}': redirect(f'/{hop + 1}') for hop in range(redirects)}
    return hops | {f'/{redirects}': session(), '/events/': stream()}


def test_five_redirects_are_followed():
    async def test() -> list[EventName]:
        async with serving(chain(5)) as server:
            return await read(f'{server.url}/0')

    assert run(test) == []


@pytest.mark.parametrize(
    'answers', [chain(6), {'/0': redirect('/1'), '/1': redirect('/0')}], ids=['six redirects', 'loop']
)
def test_more_than_five_redirects_are_an_error(answers: dict[str, Answer]):
    async def test() -> int:
        async with serving(answers) as server:
            with pytest.raises(JmapStreamError, match='more than 5 redirects'):
                _ = await read(f'{server.url}/0')
            return len(server.requests)

    assert run(test) == 6


@pytest.mark.parametrize(
    'chunks',
    [
        ['event: state\ndata: {}\n\nevent: ping\ndata: {}\n\nevent: state\ndata: {}\n\n'],
        ['event:state\ndata:{}\n\nevent:ping\ndata:{}\n\nevent:state\ndata:{}\n\n'],
        ['event: state\r\ndata: {}\r\n\r\nevent: ping\r\n\r\nevent: state\r\n\r\n'],
        ['eve', 'nt: sta', 'te\r', '\ndata: {', '}\r\n\r', '\nevent: ping\n', '\nevent: state\n', '\n'],
        [': hello\n\n\n\nevent: state\n\n: more\n\nevent: other\ndata: {}\n\ndata: unnamed\n\nevent: ping\n\n'
         'event: state\n\n'],
    ],
    ids=['plain', 'no space', 'CRLF', 'split', 'others left out'],
)  # fmt: skip
def test_state_and_ping_events_come_out_in_order(chunks: list[str]):
    async def test() -> list[EventName]:
        async with serving({'/session': session(), '/events/': stream(*chunks)}) as server:
            return await read(f'{server.url}/session')

    assert run(test) == ['state', 'ping', 'state']


def assert_no_secret(error: BaseException, log: str):
    text = ''.join(traceback.format_exception(error)) + log
    assert PASSWORD not in text
    assert AUTHORIZATION.removeprefix('Basic ') not in text


FAILURES: dict[str, tuple[dict[str, Answer], str]] = {
    **{
        f'{status} on the session': ({'/session': reply(status)}, f'GET /session gave {status}')
        for status in (401, 404, 500)
    },
    **{
        f'{status} on the stream': ({'/session': session(), '/events/': reply(status)}, f'GET /events/ gave {status}')
        for status in (401, 404, 500)
    },
    'session not JSON': ({'/session': reply(body='<html>')}, 'the session resource is not JSON'),
    'no eventSourceUrl': ({'/session': reply(body='{}')}, 'with an eventSourceUrl'),
    'eventSourceUrl not text': ({'/session': reply(body='{"eventSourceUrl": 1}')}, 'with an eventSourceUrl'),
    'eventSourceUrl not a URL': ({'/session': session('\x00')}, 'InvalidURL'),
    'content type': (
        {'/session': session(), '/events/': stream(content_type='text/html', then='stay open')},
        "content type 'text/html'",
    ),
    'break': ({'/session': session(), '/events/': stream('event: state\n\n', then='break')}, 'RemoteProtocolError'),
}


@pytest.mark.parametrize(('answers', 'reason'), FAILURES.values(), ids=FAILURES.keys())
def test_a_failure_raises_the_one_type_and_keeps_the_password_out(
    answers: dict[str, Answer], reason: str, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.DEBUG)

    async def test() -> JmapStreamError:
        async with serving(answers) as server:
            with pytest.raises(JmapStreamError, match=reason) as raised:
                _ = await read(f'{server.url}/session')
            return raised.value

    assert_no_secret(run(test), caplog.text)


def test_a_refused_connection_raises_the_one_type(caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.DEBUG)

    async def test() -> JmapStreamError:
        with pytest.raises(JmapStreamError, match='ConnectError') as raised:
            _ = await read(f'http://127.0.0.1:{free_port()}/session')
        return raised.value

    assert_no_secret(run(test), caplog.text)


@pytest.mark.parametrize('waiting_for', ['nothing', 'the opening', 'an event'])
def test_leaving_the_context_closes_the_connection(waiting_for: str):
    async def test() -> None:
        answers = {
            '/session': never if waiting_for == 'the opening' else session(),
            '/events/': stream('event: state\n\n', then='stay open'),
        }
        async with serving(answers) as server:
            reached = asyncio.Event()

            async def consume():
                async with open_jmap_stream(f'{server.url}/session', USERNAME, PASSWORD) as events:
                    assert await anext(events) == 'state'
                    if waiting_for == 'an event':
                        reached.set()
                        _ = await anext(events)

            consuming = asyncio.create_task(consume())
            if waiting_for == 'nothing':
                await consuming
            else:
                if waiting_for == 'the opening':
                    while not server.requests:
                        await asyncio.sleep(0)
                else:
                    _ = await reached.wait()
                _ = consuming.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await consuming
            _ = await server.closed.wait()

    run(test)


type Handler = Callable[[httpx2.Request], Awaitable[httpx2.Response]]


def run_on_virtual_time(monkeypatch: pytest.MonkeyPatch, handler: Handler, test: Callable[[], Awaitable[None]]):
    """Run `test` on the virtual clock, with `handler` in place of the network."""

    async def handle(transport: httpx2.AsyncHTTPTransport, request: httpx2.Request) -> httpx2.Response:
        return await handler(request)

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, 'handle_async_request', handle)

    async def timed():
        await test()

    asyncio.run(timed(), loop_factory=VirtualTimeLoop)


@pytest.mark.parametrize(
    ('session_seconds', 'stream_seconds'),
    [(3600, 0), (0, 3600), (20, 20)],
    ids=['session', 'stream', 'both together'],
)
def test_an_opening_without_an_answer_for_30_seconds_is_an_error(
    monkeypatch: pytest.MonkeyPatch, session_seconds: int, stream_seconds: int
):
    async def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == '/session':
            await asyncio.sleep(session_seconds)
            return httpx2.Response(200, json={'eventSourceUrl': TEMPLATE})
        await asyncio.sleep(stream_seconds)
        return httpx2.Response(200, headers={'Content-Type': EVENT_STREAM})

    async def test() -> None:
        with pytest.raises(JmapStreamError, match='did not open within 30 seconds') as raised:
            _ = await read('http://mail.example/session')
        assert asyncio.get_running_loop().time() == 30
        assert_no_secret(raised.value, '')

    run_on_virtual_time(monkeypatch, handler, test)


class LatePing(httpx2.AsyncByteStream):
    async def __aiter__(self) -> AsyncIterator[bytes]:
        await asyncio.sleep(3600)
        yield b'event: ping\n\n'


def test_an_open_stream_has_no_read_limit(monkeypatch: pytest.MonkeyPatch):
    read_limits: list[float | None] = []

    async def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == '/session':
            return httpx2.Response(200, json={'eventSourceUrl': TEMPLATE})
        # A real transport enforces this limit, and this one does not.
        read_limits.append(request.extensions['timeout']['read'])
        return httpx2.Response(200, headers={'Content-Type': EVENT_STREAM}, stream=LatePing())

    async def test() -> None:
        assert await read('http://mail.example/session') == ['ping']

    run_on_virtual_time(monkeypatch, handler, test)

    assert read_limits == [None]
