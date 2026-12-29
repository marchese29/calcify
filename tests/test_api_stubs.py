"""Every API handler is a stub: send each one a valid dummy request and check it raises NotImplementedError.

The inputs are valid so that FastAPI's validation passes and the request reaches the handler. As handlers are
implemented, move their cases out of this file into real tests.
"""

from dataclasses import dataclass, field
from typing import Any

import pytest
from fastapi.testclient import TestClient

from calcify.app import app

ETAG = '"etag-1"'


@dataclass(frozen=True)
class Case:
    method: str
    route: str
    """The route's path template, as registered with FastAPI."""
    path: str
    """A concrete path for the request."""
    json: Any = None
    headers: dict[str, str] = field(default_factory=dict[str, str])
    params: dict[str, str] = field(default_factory=dict[str, str])

    @property
    def id(self) -> str:
        return f'{self.method} {self.route}'


TASK = '/lists/{list_id}/tasks/{uid}'
TEMPLATE = '/templates/{template_id}'

CASES = [
    Case('GET', '/events', '/events'),
    # Tasks
    Case(
        'POST',
        '/lists/{list_id}/tasks',
        '/lists/home/tasks',
        json={'summary': 'Take out the bins', 'due': '2026-12-30', 'assignee': 'dan'},
    ),
    Case(
        'PATCH',
        TASK,
        '/lists/home/tasks/abc-123',
        json={'due': '2026-12-31T09:00:00-08:00', 'priority': 1},
        headers={'If-Match': ETAG},
    ),
    Case('DELETE', TASK, '/lists/home/tasks/abc-123', headers={'If-Match': ETAG}),
    Case('POST', f'{TASK}/complete', '/lists/home/tasks/abc-123/complete'),
    Case(
        'POST',
        f'{TASK}/postpone',
        '/lists/home/tasks/abc-123/postpone',
        json={'due': '2027-01-02', 'shift_schedule': True},
    ),
    Case('POST', f'{TASK}/skip', '/lists/home/tasks/abc-123/skip'),
    Case('GET', f'{TASK}/history', '/lists/home/tasks/abc-123/history'),
    # Templates
    Case(
        'POST',
        '/templates',
        '/templates',
        json={
            'summary': 'Start dishwasher',
            'list_id': 'home',
            'schedule': {'kind': 'none'},
            'on_completed': [
                {'kind': 'create', 'template_id': 'start-dishwasher'},
                {
                    'kind': 'create',
                    'template_id': 'empty-dishwasher',
                    'due': {'kind': 'offset', 'offset': 'PT4H'},
                    'assignee': {'kind': 'fixed', 'member': 'dan'},
                },
            ],
        },
    ),
    Case(
        'PATCH',
        TEMPLATE,
        '/templates/water-plants',
        json={
            'schedule': {'kind': 'after_completion', 'interval': 'P4D'},
            'on_completed': [
                {
                    'kind': 'create',
                    'template_id': 'water-plants',
                    'assignee': {'kind': 'rotation', 'members': ['dan', 'sam']},
                },
                {'kind': 'update', 'template_id': 'feed-plants', 'changes': {'assignee': 'sam'}},
            ],
        },
    ),
    Case('DELETE', TEMPLATE, '/templates/water-plants'),
    Case('POST', f'{TEMPLATE}/instances', '/templates/water-plants/instances', json={'assignee': 'dan'}),
    # Auth
    Case('POST', '/auth/login', '/auth/login', json={'username': 'dan', 'password': 'hunter2'}),
    Case('POST', '/auth/logout', '/auth/logout'),
    Case('GET', '/auth/oidc/callback', '/auth/oidc/callback', params={'code': 'c0de', 'state': 'st4te'}),
    Case('GET', '/me', '/me'),
]

# Routes that are implemented and so are not stubs.
IMPLEMENTED = {('GET', '/')}


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.mark.parametrize('case', CASES, ids=[c.id for c in CASES])
def test_handler_is_not_implemented(client: TestClient, case: Case):
    with pytest.raises(NotImplementedError):
        client.request(case.method, case.path, json=case.json, headers=case.headers, params=case.params)


def test_every_route_has_a_case():
    # The OpenAPI schema lists every route, including those on included routers.
    paths: dict[str, dict[str, object]] = app.openapi()['paths']
    routes = {(method.upper(), path) for path, operations in paths.items() for method in operations}
    covered = {(c.method, c.route) for c in CASES}
    assert routes - IMPLEMENTED == covered
