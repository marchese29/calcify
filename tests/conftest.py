"""The app with a database attached, for tests of its routes."""

from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import State

from calcify.api import Context, attach
from calcify.app import app
from calcify.db import Database
from calcify.model.config import OidcConfig
from tests.support.api import session_cookie, sign_in
from tests.support.clock import Clock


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
        context = Context(database, public_url, OidcConfig('http://127.0.0.1:1', 'calcify', 'test-client-secret'))
        attach(app, context)
        yield context


@pytest.fixture
def signed_in(attached: Context) -> TestClient:
    """A client with a live session."""
    token = sign_in(attached)
    return TestClient(app, headers=session_cookie(token))
