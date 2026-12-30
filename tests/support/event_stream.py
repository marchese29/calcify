"""The app under a real uvicorn server, and a reader for its event stream.

Starlette's ``TestClient`` returns a response only once it has ended, so it can't show an open stream.
"""

import asyncio
import json
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx2
import uvicorn
from fastapi import FastAPI

LIMIT_SECONDS = 10
"""How long to wait for anything that should happen. A test never asserts that it happened fast."""

type Block = tuple[str, ...]
"""The lines of one event or comment, without the blank line that ends it."""


@dataclass(frozen=True)
class Event:
    """An event's name, and its data as parsed JSON."""

    name: str
    data: Any


@asynccontextmanager
async def serving(app: FastAPI) -> AsyncGenerator[str]:
    """Serves the app on the running event loop, and yields its base URL. Close every stream before leaving."""
    config = uvicorn.Config(app, port=0, lifespan='off', log_config=None, timeout_graceful_shutdown=1)
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    try:
        await until(lambda: server.started)
        port = server.servers[0].sockets[0].getsockname()[1]
        yield f'http://127.0.0.1:{port}'
    finally:
        server.should_exit = True
        await task


async def until(condition: Callable[[], bool]):
    async with asyncio.timeout(LIMIT_SECONDS):
        while not condition():
            await asyncio.sleep(0.01)


def is_comment(block: Block) -> bool:
    return all(line.startswith(':') for line in block)


def parse_event(block: Block) -> Event:
    """Fails unless the block is one ``event:`` line and one ``data:`` line."""
    event_line, data_line = block
    assert event_line.startswith('event: ')
    assert data_line.startswith('data: ')
    return Event(event_line.removeprefix('event: '), json.loads(data_line.removeprefix('data: ')))


class EventStream:
    def __init__(self, response: httpx2.Response):
        self.response = response
        self._blocks = _blocks(response)

    async def block(self) -> Block:
        """The next event or comment."""
        async with asyncio.timeout(LIMIT_SECONDS):
            return await anext(self._blocks)

    async def event(self) -> Event:
        """The next event, past any comments."""
        async with asyncio.timeout(LIMIT_SECONDS):
            while is_comment(block := await anext(self._blocks)):
                pass
        return parse_event(block)

    async def rest(self) -> list[Block]:
        """Everything up to the end of the response. Raises if it ends with a protocol error."""
        async with asyncio.timeout(LIMIT_SECONDS):
            return [block async for block in self._blocks]


async def _blocks(response: httpx2.Response) -> AsyncIterator[Block]:
    """Splits on ``\\n`` only: event data may hold other characters that Python counts as line breaks."""
    buffer = b''
    async for chunk in response.aiter_raw():
        buffer += chunk
        *blocks, buffer = buffer.split(b'\n\n')
        for block in blocks:
            yield tuple(block.decode().split('\n'))
    assert buffer == b'', 'the response ended part of the way through a block'
