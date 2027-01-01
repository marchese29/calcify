"""The headers, bodies and success status of routes, as the OpenAPI schema gives them."""

from typing import Any

import pytest

from calcify.api.schemas import Snapshot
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
        ('post', f'{TASK}/skip', [], None, '200', _ref('SkipResult')),
        ('post', f'{TASK}/unskip', ['if-match'], None, '200', _ref('WriteResult')),
        ('get', f'{TASK}/history', [], None, '200', {'type': 'array', 'items': _ref('Task')}),
        ('get', '/api/tasks/finished', [], None, '200', {'type': 'array', 'items': _ref('FinishedTask')}),
        (
            'post',
            '/api/schedules/preview',
            [],
            _ref('SchedulePreviewRequest'),
            '200',
            {'type': 'array', 'items': _ref('ScheduleDate')},
        ),
        ('get', '/api/me', [], None, '200', _ref('Me')),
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


def test_finished_tasks_are_asked_for_since_a_time():
    parameters = app.openapi()['paths']['/api/tasks/finished']['get']['parameters']

    assert [(p['name'], p['in'], p['required']) for p in parameters] == [
        ('since', 'query', True),
        ('template', 'query', False),
    ]


@pytest.mark.parametrize(
    ('name', 'fields'),
    [
        ('Me', {'id', 'name', 'admin'}),
        ('SchedulePreviewRequest', {'schedule', 'due_rule', 'day'}),
        ('ScheduleDate', {'schedule_date', 'due'}),
    ],
)
def test_a_new_shape_requires_all_its_fields(name: str, fields: set[str]):
    shape = app.openapi()['components']['schemas'][name]

    assert set(shape['properties']) == set(shape['required']) == fields


def test_a_template_patch_must_say_whether_it_reaches_open_instances():
    schemas = app.openapi()['components']['schemas']
    patch = schemas['TemplatePatch']

    assert patch['properties']['change_open_instances']['type'] == 'boolean'
    assert patch['required'] == ['change_open_instances']
    assert 'TemplateSettings' not in schemas


def test_a_snapshot_requires_the_timezone():
    # The event stream's shapes are not in the app's schema.
    assert 'timezone' in Snapshot.model_json_schema()['required']


def test_a_skip_result_is_a_write_result_with_the_next_task_or_null():
    schemas = app.openapi()['components']['schemas']
    written, skipped = schemas['WriteResult'], schemas['SkipResult']

    following = {'anyOf': [_ref('Task'), {'type': 'null'}]}
    assert skipped['properties'] == {**written['properties'], 'next': following}
    assert set(skipped['required']) == {*written['required'], 'next'}


def test_a_finished_task_is_a_task_with_the_time_it_finished():
    schemas = app.openapi()['components']['schemas']

    assert set(schemas['FinishedTask']['properties']) == {*schemas['Task']['properties'], 'finished_at'}
    assert 'finished_at' in schemas['FinishedTask']['required']
