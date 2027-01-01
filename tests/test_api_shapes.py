"""The headers, bodies and success status of routes, as the OpenAPI schema gives them."""

from typing import Any

import pytest

from calcify.app import app

TASK = '/api/lists/{list_id}/tasks/{uid}'
MEMBER = '/api/members/{member_id}'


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
        ('post', f'{TASK}/skip', [], None, '200', _ref('WriteResult')),
        ('get', f'{TASK}/history', [], None, '200', {'type': 'array', 'items': _ref('Task')}),
        ('get', '/api/status', [], None, '200', _ref('SyncStatus')),
        ('get', '/api/members', [], None, '200', {'type': 'array', 'items': _ref('Member')}),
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
