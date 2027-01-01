"""Fixtures for tests of the app: its routes with a database and an empty local copy attached, and calcify run
against the test server.
"""

import asyncio
from collections.abc import Iterator
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import State

from calcify.api import Context, Membership, TemplateCatalog, attach
from calcify.app import app
from calcify.db import Database
from calcify.model.config import OidcConfig
from calcify.model.kept_etags import KeptETags
from calcify.state import load_state
from tests.support.account import TIMEZONE
from tests.support.api import session_cookie, sign_in
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import dav_client
from tests.support.calcify_process import Settings
from tests.support.clock import Clock
from tests.support.process import held_port
from tests.support.stand_in import Proxy, serving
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
        context = Context(
            database, public_url, oidc, state, state, state, state, membership, templates, TIMEZONE, KeptETags()
        )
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


@pytest.fixture
def port() -> Iterator[int]:
    """Where a test runs calcify. Held, or the proxy could be given it and answer in calcify's place."""
    with held_port() as port:
        yield port


@pytest.fixture
def settings(tmp_path: Path, port: int, caldav_server: CalDavAccount) -> Settings:
    return Settings(tmp_path / 'calcify.db', f'http://127.0.0.1:{port}', caldav_server)


@pytest.fixture
def dav(caldav_server: CalDavAccount) -> Iterator[httpx2.Client]:
    with dav_client(caldav_server) as client:
        yield client


@pytest.fixture
def proxy(dav: httpx2.Client) -> Iterator[Proxy]:
    """Stands between calcify and the CalDAV server."""
    with serving(Proxy(dav)) as running:
        yield running
