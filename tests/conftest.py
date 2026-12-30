"""The app with a database and an empty local copy attached, for tests of its routes."""

import asyncio
from collections.abc import Iterator
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import State

from calcify.api import Context, Membership, TemplateCatalog, attach
from calcify.app import app
from calcify.db import Database
from calcify.model.config import OidcConfig
from calcify.state import load_state
from tests.support.account import TIMEZONE
from tests.support.api import session_cookie, sign_in
from tests.support.clock import Clock
from tests.support.task_store import InMemoryTaskStore


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def public_url() -> str:
    return 'https://calcify.example'


@pytest.fixture
def attached(tmp_path: Path, clock: Clock, public_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[Context]:
    """Attaches to the app for one test. ``app`` is shared, so its state is put back afterwards."""
    monkeypatch.setattr(app, 'state', State())
    with closing(Database(tmp_path / 'calcify.db', clock=clock)) as database:
        # No provider listens there. A test that signs in attaches its own.
        oidc = OidcConfig('http://127.0.0.1:1', 'calcify', 'test-client-secret')
        state = asyncio.run(load_state(InMemoryTaskStore([])))
        membership, templates = Membership(database), TemplateCatalog(database)
        context = Context(database, public_url, oidc, state, state, membership, templates, TIMEZONE)
        attach(app, context)
        yield context


@pytest.fixture(params=['made-up', 'expired', 'ended'])
def dead_token(request: pytest.FixtureRequest, attached: Context, clock: Clock) -> str:
    token = sign_in(attached)
    if request.param == 'made-up':
        return 'made-up'
    if request.param == 'expired':
        clock.now += timedelta(days=90).total_seconds()
    else:
        attached.database.end_session(token)
    return token


@pytest.fixture
def signed_in(attached: Context) -> TestClient:
    """A client with a live session."""
    token = sign_in(attached)
    return TestClient(app, headers=session_cookie(token))
