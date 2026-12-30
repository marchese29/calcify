"""Handlers that are still stubs: send each one a valid request, signed in, and check it raises NotImplementedError.

The inputs are valid so that FastAPI's validation passes and the request reaches the handler. As handlers are
implemented, move their cases out of this file into real tests.
"""

from dataclasses import dataclass, field
from typing import Any

import pytest
from fastapi.testclient import TestClient

from calcify.app import app
from tests.support.api import operations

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

    @property
    def id(self) -> str:
        return f'{self.method} {self.route}'


TASK = '/lists/{list_id}/tasks/{uid}'
TEMPLATE = '/templates/{template_id}'
MEMBER = '/members/{member_id}'

CASES = [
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
    Case('POST', f'{TASK}/reopen', '/lists/home/tasks/abc-123/reopen', headers={'If-Match': ETAG}),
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
    # Members
    Case('GET', '/members', '/members'),
    Case('PATCH', MEMBER, '/members/sam', json={'name': 'Sam'}),
    Case('DELETE', MEMBER, '/members/sam'),
]

# Routes that are implemented and so are not stubs.
IMPLEMENTED = {
    ('GET', '/'),
    ('GET', '/events'),
    ('GET', '/me'),
    ('GET', '/auth/login'),
    ('GET', '/auth/oidc/callback'),
    ('POST', '/auth/logout'),
}


@pytest.mark.parametrize('case', CASES, ids=[c.id for c in CASES])
def test_handler_is_not_implemented(signed_in: TestClient, case: Case):
    with pytest.raises(NotImplementedError):
        signed_in.request(case.method, case.path, json=case.json, headers=case.headers)


def test_every_route_has_a_case():
    covered = {(c.method, c.route) for c in CASES}
    assert operations() - IMPLEMENTED == covered


@pytest.mark.parametrize('case', CASES, ids=[c.id for c in CASES])
def test_a_stub_needs_a_session(case: Case):
    response = TestClient(app).request(case.method, case.path, json=case.json, headers=case.headers)

    assert response.status_code == 401


def _ref(name: str) -> dict[str, str]:
    return {'$ref': f'#/components/schemas/{name}'}


def _body(content: dict[str, Any]) -> Any:
    """The schema of a JSON body, without the title FastAPI makes up for it."""
    schema = content['content']['application/json']['schema']
    return {key: value for key, value in schema.items() if key != 'title'}


@pytest.mark.parametrize(
    ('method', 'route', 'headers', 'request_body', 'success', 'response_body'),
    [
        ('post', f'{TASK}/reopen', ['if-match'], None, '200', _ref('WriteResult')),
        ('get', '/members', [], None, '200', {'type': 'array', 'items': _ref('Member')}),
        ('patch', MEMBER, [], _ref('MemberPatch'), '200', _ref('Member')),
        ('delete', MEMBER, [], None, '204', None),
    ],
)
def test_a_route_has_its_shapes(
    method: str,
    route: str,
    headers: list[str],
    request_body: dict[str, str] | None,
    success: str,
    response_body: dict[str, object] | None,
):
    operation = app.openapi()['paths'][route][method]

    assert [p['name'] for p in operation.get('parameters', []) if p['in'] == 'header'] == headers
    assert (_body(operation['requestBody']) if 'requestBody' in operation else None) == request_body
    response = operation['responses'][success]
    assert (_body(response) if 'content' in response else None) == response_body


@pytest.mark.parametrize('body', [{}, {'name': ''}, {'name': 'Sam', 'id': 'sam'}])
def test_a_rename_takes_only_a_name(signed_in: TestClient, body: dict[str, str]):
    assert signed_in.patch('/members/sam', json=body).status_code == 422
