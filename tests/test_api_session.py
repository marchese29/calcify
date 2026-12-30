"""The session check on every route, ``GET /me``, logout and the session cookie."""

import os
import re
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi import Response
from fastapi.testclient import TestClient

from calcify.api import Context
from calcify.api.session import set_session_cookie
from calcify.app import app
from tests.support.api import operations, session_cookie, sign_in
from tests.support.clock import Clock

OPEN = {('GET', '/'), ('GET', '/auth/login'), ('GET', '/auth/oidc/callback')}
"""The only operations that need no session."""

OPERATIONS = sorted(operations())
PROTECTED = [operation for operation in OPERATIONS if operation not in OPEN]


def _status(method: str, route: str, headers: dict[str, str]) -> int:
    client = TestClient(app, raise_server_exceptions=False)
    return client.request(method, re.sub(r'\{\w+\}', 'x', route), headers=headers).status_code


# Nothing is attached to the app here: without a cookie the answer must not depend on it.
@pytest.mark.parametrize(('method', 'route'), OPERATIONS)
def test_only_the_open_routes_answer_without_a_cookie(method: str, route: str):
    assert (_status(method, route, {}) == 401) == ((method, route) not in OPEN)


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


@pytest.mark.parametrize(('method', 'route'), PROTECTED)
def test_a_token_without_a_live_session_is_refused(method: str, route: str, dead_token: str):
    assert _status(method, route, session_cookie(dead_token)) == 401


@pytest.mark.parametrize('headers', [{}, session_cookie('made-up')], ids=['no-cookie', 'made-up'])
def test_the_session_is_checked_before_the_body(attached: Context, headers: dict[str, str]):
    response = TestClient(app).post('/lists/home/tasks', json={}, headers=headers)

    assert response.status_code == 401


def test_me_is_the_signed_in_member(signed_in: TestClient):
    response = signed_in.get('/me')

    assert response.status_code == 200
    assert response.json() == {'id': 'dan', 'name': 'Dan'}


def test_logout_ends_only_its_own_session(attached: Context):
    token, other = sign_in(attached), sign_in(attached)
    client = TestClient(app)

    assert client.post('/auth/logout', headers=session_cookie(token)).status_code == 204

    assert client.get('/me', headers=session_cookie(token)).status_code == 401
    assert client.get('/me', headers=session_cookie(other)).status_code == 200


def _attributes(set_cookie: str) -> tuple[str, set[str]]:
    """The ``name=value`` of a ``Set-Cookie`` header, and its attributes in lower case."""
    pair, *attributes = set_cookie.split('; ')
    return pair, {attribute.lower() for attribute in attributes}


# The request's scheme is the opposite of ``public_url``'s, to show that it isn't what decides ``Secure``.
@pytest.mark.parametrize(
    ('public_url', 'request_url', 'secure'),
    [
        ('https://calcify.example', 'http://testserver', {'secure'}),
        ('http://calcify.example', 'https://testserver', set[str]()),
    ],
)
def test_the_session_cookie_is_set_and_cleared_with_the_same_attributes(
    attached: Context, public_url: str, request_url: str, secure: set[str]
):
    shared = {'httponly', 'samesite=strict', 'path=/'} | secure
    token = sign_in(attached)

    response = Response()
    set_session_cookie(response, token, public_url)
    cleared = TestClient(app, base_url=request_url).post('/auth/logout', headers=session_cookie(token))

    assert _attributes(response.headers['set-cookie']) == (f'calcify_session={token}', shared | {'max-age=7776000'})
    assert _attributes(cleared.headers['set-cookie']) == ('calcify_session=""', shared | {'max-age=0'})


def test_importing_the_app_without_a_config_creates_no_file(tmp_path: Path):
    environment = {name: value for name, value in os.environ.items() if name != 'CALCIFY_CONFIG'}

    _ = subprocess.run([sys.executable, '-c', 'from calcify.app import app'], cwd=tmp_path, env=environment, check=True)

    assert list(tmp_path.iterdir()) == []
