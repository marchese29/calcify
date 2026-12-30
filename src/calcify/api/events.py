"""The event stream (design doc 7.1)."""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from calcify.api.context import Context, attached_context
from calcify.api.session import SessionToken, SignedInMember
from calcify.api.wire import KEEP_ALIVE, SnapshotEvent, change_event, encode, snapshot_event
from calcify.model.changes import TaskChange

router = APIRouter(tags=['events'])

# `Content-Type` is given as a header, so that no charset is added to it.
_HEADERS = {'Content-Type': 'text/event-stream', 'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'}


async def _subscribed(
    _member: SignedInMember,
    context: Annotated[Context, Depends(attached_context)],
) -> AsyncGenerator[tuple[SnapshotEvent, AsyncIterator[TaskChange]]]:
    """The snapshot and the changes after it. The subscription is held until the response is over.

    The signed-in member is declared so that the session is checked before anything is read or subscribed.
    """
    members = await run_in_threadpool(context.database.members)
    async with context.feed.subscribe() as subscription:
        yield snapshot_event(members, subscription.lists, subscription.open_tasks), subscription.changes


type Subscribed = Annotated[tuple[SnapshotEvent, AsyncIterator[TaskChange]], Depends(_subscribed)]


async def _stream(
    snapshot: bytes, changes: AsyncIterator[TaskChange], context: Context, token: str
) -> AsyncGenerator[bytes]:
    """The snapshot, then an event for each change, until the changes or the session end, or calcify stops."""
    yield snapshot
    loop = asyncio.get_running_loop()
    beat = loop.time() + context.keep_alive_seconds
    stopped = asyncio.ensure_future(context.stopping.wait())
    # Kept across keep-alives until it has a result. None is the end of the changes.
    reading = asyncio.ensure_future(anext(changes, None))
    try:
        while not context.stopping.is_set():
            if loop.time() >= beat:
                if await run_in_threadpool(context.database.member_for_token, token) is None:
                    return
                yield KEEP_ALIVE
                beat = loop.time() + context.keep_alive_seconds
            _ = await asyncio.wait((reading, stopped), timeout=beat - loop.time(), return_when=asyncio.FIRST_COMPLETED)
            if not reading.done():
                continue
            change = reading.result()
            if change is None:
                return
            reading = asyncio.ensure_future(anext(changes, None))
            if event := change_event(change):
                yield encode(event)
    finally:
        _ = stopped.cancel()
        _ = reading.cancel()


@router.get('/events', response_class=StreamingResponse)
async def stream_events(
    token: SessionToken,
    context: Annotated[Context, Depends(attached_context)],
    subscribed: Subscribed,
) -> StreamingResponse:
    """Server-sent events: a ``snapshot`` first, then every change while the client stays connected."""
    snapshot, changes = subscribed
    # The snapshot is encoded before the response starts, so that a failure is still a 500.
    return StreamingResponse(_stream(encode(snapshot), changes, context, token), headers=_HEADERS)
