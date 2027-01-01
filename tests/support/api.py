"""Helpers for tests of the app's routes."""

import threading
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone

import httpx2
import pytest

from calcify.api import Context, attach
from calcify.api.session import SESSION_COOKIE
from calcify.app import app
from calcify.db import Database, Identity
from calcify.model.duration import CalendarDuration
from calcify.model.ports import WritableTaskStore
from calcify.model.tasks import Alarm, ETag, ListId, Task, TaskUid, TemplateId
from calcify.model.templates import NoAssignee, NoDeadline, NoSchedule, Template
from calcify.state import State, load_state
from tests.support.event_stream import LIMIT_SECONDS

SETTLE_SECONDS = 0.5
"""How long the other side of a held database call is given to finish. Under a lock it can't, and the test goes on."""


def hold(monkeypatch: pytest.MonkeyPatch, database: Database, method: str) -> tuple[threading.Event, threading.Event]:
    """Holds the database method once it has done its work, before it returns. Gives ``reached`` and ``release``."""
    real = getattr(database, method)
    reached, release = threading.Event(), threading.Event()

    def held(*args: object) -> object:
        result = real(*args)
        reached.set()
        _ = release.wait(LIMIT_SECONDS)
        return result

    monkeypatch.setattr(database, method, held)
    return reached, release


def a_template(template_id: TemplateId = 'bins', summary: str = 'Take out the bins') -> Template:
    return Template(
        id=template_id,
        summary=summary,
        description=None,
        priority=0,
        categories=(),
        alarm=None,
        list_id='chores',
        schedule=NoSchedule(),
        due_rule=NoDeadline(),
        assignee=NoAssignee(),
        on_completed=(),
        apply_edits_to_open_instances=False,
    )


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


def _utc_now() -> datetime:
    return datetime.now(UTC)


@asynccontextmanager
async def serving_tasks(
    context: Context, store: WritableTaskStore, *, now: Callable[[], datetime] = _utc_now
) -> AsyncGenerator[tuple[httpx2.AsyncClient, State]]:
    """The app with a local copy of ``store``, and a signed-in client that runs it on this event loop.

    ``now`` is the copy's clock.
    """
    state = await load_state(store, now=now)
    context = replace(context, feed=state, writer=state, reader=state, syncs=state)
    attach(app, context)
    headers = session_cookie(sign_in(context))
    transport = httpx2.ASGITransport(app)
    async with httpx2.AsyncClient(transport=transport, base_url=context.public_url, headers=headers) as client:
        yield client, state
