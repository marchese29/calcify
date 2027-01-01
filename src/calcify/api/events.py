"""The event stream (design doc 7.1)."""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from calcify.api.context import AttachedContext, Context
from calcify.api.membership import MemberChange
from calcify.api.session import SessionToken, SignedInMember
from calcify.api.wire import (
    KEEP_ALIVE,
    SnapshotEvent,
    change_event,
    encode,
    snapshot_event,
    template_change_event,
)
from calcify.model.changes import Change, TemplateChange

router = APIRouter(tags=['events'])

# `Content-Type` is given as a header, so that no charset is added to it.
_HEADERS = {'Content-Type': 'text/event-stream', 'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'}


@dataclass(frozen=True, slots=True)
class _Subscribed:
    """The snapshot, and the changes after it."""

    snapshot: SnapshotEvent
    member_changes: AsyncIterator[MemberChange]
    template_changes: AsyncIterator[TemplateChange]
    changes: AsyncIterator[Change]


async def _subscribed(
    member: SignedInMember,
    context: AttachedContext,
) -> AsyncGenerator[_Subscribed]:
    """The subscriptions are held until the response is over.

    Asking for the signed-in member checks the session before anything is read or subscribed.
    """
    async with (
        context.membership.subscribe(member.id) as membership,
        context.templates.subscribe() as templates,
        context.feed.subscribe() as subscription,
    ):
        snapshot = snapshot_event(
            membership.members, subscription.lists, templates.templates, subscription.open_tasks, context.timezone
        )
        yield _Subscribed(snapshot, membership.changes, templates.changes, subscription.changes)


type Subscribed = Annotated[_Subscribed, Depends(_subscribed)]


async def _stream(snapshot: bytes, subscribed: _Subscribed, context: Context, token: str) -> AsyncGenerator[bytes]:
    """The snapshot, then an event for each change, until any of the changes or the session end, or calcify stops."""
    yield snapshot
    loop = asyncio.get_running_loop()
    beat = loop.time() + context.keep_alive_seconds
    stopped = asyncio.ensure_future(context.stopping.wait())
    # Each is kept across keep-alives until it has a result. None is the end of its changes.
    reading = asyncio.ensure_future(anext(subscribed.changes, None))
    reading_members = asyncio.ensure_future(anext(subscribed.member_changes, None))
    reading_templates = asyncio.ensure_future(anext(subscribed.template_changes, None))
    try:
        while not context.stopping.is_set():
            if loop.time() >= beat:
                if await run_in_threadpool(context.database.member_for_token, token) is None:
                    return
                yield KEEP_ALIVE
                beat = loop.time() + context.keep_alive_seconds
            _ = await asyncio.wait(
                (reading, reading_members, reading_templates, stopped),
                timeout=beat - loop.time(),
                return_when=asyncio.FIRST_COMPLETED,
            )
            # Members first: the end of theirs is seen before any other event that is ready at the same time.
            # One event of each other kind may still follow a removal that lands while an event is being sent.
            if reading_members.done():
                member_change = reading_members.result()
                if member_change is None:
                    return
                reading_members = asyncio.ensure_future(anext(subscribed.member_changes, None))
                yield encode(member_change)
            if reading_templates.done():
                template_change = reading_templates.result()
                if template_change is None:
                    return
                reading_templates = asyncio.ensure_future(anext(subscribed.template_changes, None))
                yield encode(template_change_event(template_change))
            if reading.done():
                change = reading.result()
                if change is None:
                    return
                reading = asyncio.ensure_future(anext(subscribed.changes, None))
                if event := change_event(change):
                    yield encode(event)
    finally:
        _ = stopped.cancel()
        _ = reading.cancel()
        _ = reading_members.cancel()
        _ = reading_templates.cancel()


@router.get('/events', response_class=StreamingResponse)
async def stream_events(
    token: SessionToken,
    context: AttachedContext,
    subscribed: Subscribed,
) -> StreamingResponse:
    """Server-sent events: a ``snapshot`` first, then every change while the client stays connected."""
    # The snapshot is encoded before the response starts, so that a failure is still a 500.
    stream = _stream(encode(subscribed.snapshot), subscribed, context, token)
    return StreamingResponse(stream, headers=_HEADERS)
