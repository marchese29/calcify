"""Helpers for tests of the app's routes."""

from calcify.api import Context
from calcify.api.session import SESSION_COOKIE
from calcify.app import app
from calcify.db import Identity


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
