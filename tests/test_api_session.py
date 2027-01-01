"""The session check on every route, ``GET /api/me``, logout and the session cookie."""

import os
import re
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi import Response
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from calcify.api import Context, attach
from calcify.api.session import set_session_cookie
from calcify.app import app
from tests.support.api import operations, session_cookie, sign_in

OPEN = {('GET', '/auth/login'), ('GET', '/auth/oidc/callback')}
"""The only operations that need no session."""

API_ROUTES = [
    ('GET', '/events'),
    ('POST', '/lists/x/tasks'),
    ('PATCH', '/lists/x/tasks/x'),
    ('DELETE', '/lists/x/tasks/x'),
    ('POST', '/lists/x/tasks/x/complete'),
    ('POST', '/lists/x/tasks/x/reopen'),
    ('POST', '/lists/x/tasks/x/postpone'),
    ('POST', '/lists/x/tasks/x/skip'),
    ('POST', '/lists/x/tasks/x/unskip'),
    ('GET', '/lists/x/tasks/x/history'),
    ('GET', '/tasks/finished'),
    ('POST', '/schedules/preview'),
    ('POST', '/templates'),
    ('PATCH', '/templates/x'),
    ('DELETE', '/templates/x'),
    ('POST', '/templates/x/instances'),
    ('GET', '/me'),
    ('GET', '/status'),
    ('GET', '/members'),
    ('PATCH', '/members/x'),
    ('DELETE', '/members/x'),
]
"""The routes of design doc 7.1 to 7.3 that exist, without their ``/api`` prefix."""

OPERATIONS = sorted(operations())
PROTECTED = [operation for operation in OPERATIONS if operation not in OPEN]


def _status(method: str, route: str, headers: dict[str, str]) -> int:
    client = TestClient(app, raise_server_exceptions=False)
    return client.request(method, re.sub(r'\{\w+\}', 'x', route), headers=headers).status_code


# Nothing is attached to the app here: without a cookie the answer must not depend on it.
@pytest.mark.parametrize(('method', 'route'), OPERATIONS)
def test_only_the_open_routes_answer_without_a_cookie(method: str, route: str):
    assert (_status(method, route, {}) == 401) == ((method, route) not in OPEN)


@pytest.mark.parametrize(('method', 'route'), PROTECTED)
def test_a_token_without_a_live_session_is_refused(method: str, route: str, dead_token: str):
    assert _status(method, route, session_cookie(dead_token)) == 401


def test_every_route_and_operation_of_the_app_is_under_api_or_auth():
    paths = [str(route.path) for route in iter_route_contexts(app.routes)]
    paths += [path for _, path in OPERATIONS]

    assert [path for path in paths if not path.startswith(('/api/', '/auth/'))] == []


@pytest.mark.parametrize(('method', 'path'), API_ROUTES)
def test_an_api_route_needs_a_session_at_its_api_path(method: str, path: str):
    assert _status(method, f'/api{path}', {}) == 401


# Without its prefix an API path is the front end's, which answers only GET and HEAD.
@pytest.mark.parametrize('path', [path for method, path in API_ROUTES if method == 'GET'])
def test_a_get_of_an_api_path_without_its_prefix_is_the_index_page(path: str):
    client = TestClient(app)
    response = client.get(path)

    assert response.status_code == 200
    assert response.content == client.get('/').content


@pytest.mark.parametrize(('method', 'path'), [route for route in API_ROUTES if route[0] != 'GET'])
def test_another_method_on_an_api_path_without_its_prefix_is_refused(method: str, path: str):
    assert _status(method, path, {}) == 405


@pytest.mark.parametrize('path', ['/api/openapi.json', '/api/docs'])
def test_the_schema_and_its_page_need_no_session(path: str):
    assert TestClient(app).get(path).status_code == 200


@pytest.mark.parametrize('headers', [{}, session_cookie('made-up')], ids=['no-cookie', 'made-up'])
def test_the_session_is_checked_before_the_body(attached: Context, headers: dict[str, str]):
    response = TestClient(app).post('/api/lists/home/tasks', json={}, headers=headers)

    assert response.status_code == 401


def test_me_says_that_the_admin_is_the_admin(attached: Context):
    attach(app, replace(attached, admin='dan'))
    client = TestClient(app, headers=session_cookie(sign_in(attached)))

    response = client.get('/api/me')

    assert response.status_code == 200
    assert response.json() == {'id': 'dan', 'name': 'Dan', 'admin': True}


@pytest.mark.parametrize('admin_id', ['sam', None], ids=['another', 'nobody'])
def test_me_says_that_anyone_else_is_not_the_admin(attached: Context, admin_id: str | None):
    attach(app, replace(attached, admin=admin_id))
    client = TestClient(app, headers=session_cookie(sign_in(attached)))

    response = client.get('/api/me')

    assert response.status_code == 200
    assert response.json() == {'id': 'dan', 'name': 'Dan', 'admin': False}


def test_logout_ends_only_its_own_session(attached: Context):
    token, other = sign_in(attached), sign_in(attached)
    client = TestClient(app)

    assert client.post('/auth/logout', headers=session_cookie(token)).status_code == 204

    assert client.get('/api/me', headers=session_cookie(token)).status_code == 401
    assert client.get('/api/me', headers=session_cookie(other)).status_code == 200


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
