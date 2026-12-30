"""Helpers for tests of the app's routes."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import httpx2

from calcify.api import Context, attach
from calcify.api.session import SESSION_COOKIE
from calcify.app import app
from calcify.db import Identity
from calcify.model.duration import CalendarDuration
from calcify.model.ports import WritableTaskStore
from calcify.model.tasks import Alarm, ETag, ListId, Task, TaskUid
from calcify.state import State, load_state

EVERY_FIELD = {
    'summary': 'Water the plants',
    'description': 'The ones by the window',
    'due': '2027-01-02T09:30:00+05:30',
    'start': '2027-01-01T08:00:00+05:30',
    'priority': 3,
    'categories': ['home', 'garden'],
    'alarm': {'before_due': 'PT15M'},
    'assignee': 'dan',
}
"""Sets every field of ``TaskCreate``. ``due`` and ``start`` are both times: the codec refuses a day mixed with one."""


def every_field_task(list_id: ListId, uid: TaskUid, etag: ETag) -> Task:
    """The task that ``EVERY_FIELD`` is stored as."""
    offset = timezone(timedelta(hours=5, minutes=30))
    return Task(
        list_id=list_id,
        uid=uid,
        etag=etag,
        summary='Water the plants',
        description='The ones by the window',
        due=datetime(2027, 1, 2, 9, 30, tzinfo=offset),
        start=datetime(2027, 1, 1, 8, tzinfo=offset),
        priority=3,
        categories=('home', 'garden'),
        alarm=Alarm(CalendarDuration.parse('PT15M')),
        assignee='dan',
    )


def operations() -> set[tuple[str, str]]:
    """Every method and route template in the OpenAPI schema, including those on included routers."""
    paths: dict[str, dict[str, object]] = app.openapi()['paths']
    return {(method.upper(), path) for path, methods in paths.items() for method in methods}


_TEST_MEMBER = Identity('sub-1', 'Dan')


def sign_in(context: Context, identity: Identity = _TEST_MEMBER) -> str:
    """Signs a member in, by default the test member, and returns the session token.

    No open stream is told of it, so call it only while none is open.
    """
    return context.database.sign_in(identity).token


def session_cookie(token: str) -> dict[str, str]:
    """Request headers that send ``token`` as the session cookie."""
    return {'Cookie': f'{SESSION_COOKIE}={token}'}


@asynccontextmanager
async def serving_tasks(context: Context, store: WritableTaskStore) -> AsyncGenerator[tuple[httpx2.AsyncClient, State]]:
    """The app with a local copy of ``store``, and a signed-in client that runs it on this event loop."""
    state = await load_state(store)
    context = replace(context, feed=state, writer=state)
    attach(app, context)
    headers = session_cookie(sign_in(context))
    transport = httpx2.ASGITransport(app)
    async with httpx2.AsyncClient(transport=transport, base_url=context.public_url, headers=headers) as client:
        yield client, state
