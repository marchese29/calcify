from datetime import UTC, datetime
from datetime import time as clock_time

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from pydantic import ValidationError
from pydantic.json_schema import JsonSchemaMode

from calcify.api import schemas
from calcify.model.duration import CalendarDuration

FRACTIONAL = '2026-12-31T09:00:00.999999Z'


def test_a_fraction_of_a_second_is_truncated_from_a_time():
    patch = schemas.TaskPatch.model_validate({'due': FRACTIONAL, 'start': FRACTIONAL})

    assert patch.due == patch.start == datetime(2026, 12, 31, 9, tzinfo=UTC)


def test_a_patch_cannot_clear_the_summary():
    with pytest.raises(ValidationError):
        schemas.TaskPatch.model_validate({'summary': None})


@pytest.mark.parametrize('state', ['waiting', ''], ids=['unknown', 'empty'])
def test_a_patch_takes_no_other_state(state: str):
    with pytest.raises(ValidationError):
        schemas.TaskPatch.model_validate({'state': state})


@pytest.mark.parametrize(
    'reason',
    ['', '   ', 'a\nb', 'a\rb', 'a\tb', 'a\x00b', 'a\x7fb', 'a\x85b', 'a\u2028b', 'a\u2029b'],
    ids=['empty', 'only spaces', 'LF', 'CR', 'tab', 'U+0000', 'U+007F', 'U+0085', 'U+2028', 'U+2029'],
)
def test_a_blocked_reason_is_one_line_with_something_in_it(reason: str):
    with pytest.raises(ValidationError):
        schemas.TaskPatch.model_validate({'blocked_reason': reason})


def test_a_blocked_reason_is_taken_as_sent():
    body = {'blocked_reason': '  Waiting for José, and the \U0001f527 part  '}

    assert schemas.TaskPatch.model_validate(body).model_dump(exclude_unset=True) == body


@pytest.mark.parametrize('schema', [schemas.TaskCreate, schemas.TaskPatch])
@pytest.mark.parametrize('summary', ['', ' \t\n\u00a0'], ids=['empty', 'only whitespace'])
def test_a_blank_summary_is_rejected(schema: type[schemas.Schema], summary: str):
    with pytest.raises(ValidationError):
        schema.model_validate({'summary': summary})


@pytest.mark.parametrize('schema', [schemas.TaskCreate, schemas.TaskPatch])
def test_a_summary_is_taken_as_sent(schema: type[schemas.Schema]):
    body = {'summary': ' Bins '}

    assert schema.model_validate(body).model_dump(exclude_unset=True) == body


@pytest.mark.parametrize('body', [{}, {'summary': 'x'}], ids=['no summary', 'a summary'])
def test_a_patch_may_leave_the_summary_out_or_replace_it(body: dict[str, str]):
    patch = schemas.TaskPatch.model_validate(body)

    assert patch.model_dump(exclude_unset=True) == body


def test_the_patch_schema_publishes_the_summary_as_a_string_only():
    summary = schemas.TaskPatch.model_json_schema()['properties']['summary']

    assert summary['type'] == 'string'
    assert 'anyOf' not in summary
    assert 'default' not in summary


@pytest.mark.parametrize(
    'body',
    [{'before_due': 'P1DT2H'}, {'before_due': CalendarDuration(days=1, seconds=7200)}],
)
def test_a_duration_keeps_its_days_apart(body: dict[str, object]):
    alarm = schemas.Alarm.model_validate(body)

    assert alarm.before_due == CalendarDuration(days=1, seconds=7200)
    assert alarm.model_dump_json() == '{"before_due":"P1DT2H"}'


@pytest.mark.parametrize('mode', ['validation', 'serialization'])
def test_the_alarm_schema_states_its_default_as_a_string(mode: JsonSchemaMode):
    assert schemas.Alarm.model_json_schema(mode=mode)['properties']['before_due']['default'] == 'PT0S'


def test_an_alarm_defaults_to_the_due_time():
    assert schemas.Alarm().before_due == CalendarDuration()
    assert schemas.Alarm.model_validate({}).before_due == CalendarDuration()


@pytest.mark.parametrize('value', ['P1Y', 'PT1.5S', '1 day', 3600])
def test_a_value_that_is_no_duration_is_rejected(value: object):
    with pytest.raises(ValidationError):
        schemas.OffsetDue.model_validate({'kind': 'offset', 'offset': value})


def test_due_time_without_a_timezone_is_rejected(signed_in: TestClient):
    # Not midnight, which Pydantic would read as a plain date.
    response = signed_in.patch(
        '/api/lists/home/tasks/abc-123', json={'due': '2026-12-31T09:00:00'}, headers={'If-Match': '"etag-1"'}
    )

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


@pytest.mark.parametrize('body', [{'due': '2027-01-02', 'shift_schedule': False}, {'due': None}, {}])
def test_a_postpone_body_of_the_wrong_shape_is_rejected(signed_in: TestClient, body: dict[str, object]):
    response = signed_in.post('/api/lists/home/tasks/abc-123/postpone', json=body)

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


@pytest.mark.parametrize(
    ('method', 'path', 'body'),
    [
        ('POST', '/api/templates', {'summary': 'Bins', 'list_id': 'home', 'change_open_instances': True}),
        ('POST', '/api/templates', {'summary': 'Bins', 'list_id': 'home', 'settings': {}}),
        ('PATCH', '/api/templates/bins', {'change_open_instances': True, 'settings': {}}),
    ],
)
def test_a_field_that_the_body_does_not_have_is_refused(
    signed_in: TestClient, method: str, path: str, body: dict[str, object]
):
    response = signed_in.request(method, path, json=body, headers={'If-Match': '"etag-1"'})

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
    assert [error['type'] for error in response.json()['detail']] == ['extra_forbidden']


TEMPLATE_BODIES = [schemas.TemplateCreate, schemas.TemplatePatch, schemas.InstanceChanges]


def _template_body(schema: type[schemas.Schema], fields: dict[str, object]) -> dict[str, object]:
    """``fields`` in a body of ``schema`` that is otherwise valid."""
    required: dict[type[schemas.Schema], dict[str, object]] = {
        schemas.TemplateCreate: {'summary': 'Bins', 'list_id': 'home'},
        schemas.TemplatePatch: {'change_open_instances': False},
    }
    return required.get(schema, {}) | fields


@pytest.mark.parametrize('schema', TEMPLATE_BODIES)
@pytest.mark.parametrize(
    'fields',
    [
        {'summary': ''},
        {'summary': ' \t\n\u00a0'},
        {'summary': 'Bi\x00ns'},
        {'description': 'a\x1bb'},
        {'categories': ['a\x7f']},
        {'categories': ['']},
        {'alarm': {'before_due': '-PT1H'}},
    ],
    ids=[
        'empty summary',
        'blank summary',
        'control in summary',
        'control in description',
        'control in category',
        'empty category',
        'alarm after due',
    ],
)
def test_a_template_value_that_could_not_be_written_is_refused(schema: type[schemas.Schema], fields: dict[str, object]):
    with pytest.raises(ValidationError):
        schema.model_validate(_template_body(schema, fields))


@pytest.mark.parametrize('schema', TEMPLATE_BODIES)
def test_template_text_may_hold_tabs_and_line_breaks(schema: type[schemas.Schema]):
    fields: dict[str, object] = {'description': 'one\n\ttwo\r\n'}

    body = schema.model_validate(_template_body(schema, fields))

    assert body.model_dump(exclude_unset=True)['description'] == 'one\n\ttwo\r\n'


@pytest.mark.parametrize('schema', [schemas.TemplatePatch, schemas.InstanceChanges])
@pytest.mark.parametrize('field', ['description', 'alarm', 'priority', 'categories'])
def test_null_clears_a_field(schema: type[schemas.Schema], field: str):
    body = _template_body(schema, {field: None})

    assert schema.model_validate(body).model_dump(exclude_unset=True) == body


def test_an_update_may_clear_the_assignee():
    assert schemas.InstanceChanges.model_validate({'assignee': None}).model_dump() == {'assignee': None}


@pytest.mark.parametrize(
    ('schema', 'field'),
    [
        (schemas.TemplatePatch, 'summary'),
        (schemas.TemplatePatch, 'list_id'),
        (schemas.TemplatePatch, 'schedule'),
        (schemas.TemplatePatch, 'assignee'),
        (schemas.TemplatePatch, 'on_completed'),
        (schemas.TemplatePatch, 'change_open_instances'),
        (schemas.InstanceChanges, 'summary'),
    ],
)
def test_null_is_refused_for_a_field_that_cannot_be_cleared(schema: type[schemas.Schema], field: str):
    with pytest.raises(ValidationError) as refused:
        schema.model_validate(_template_body(schema, {field: None}))

    assert {error['loc'][0] for error in refused.value.errors()} == {field}


@pytest.mark.parametrize('field', ['due', 'start'])
def test_an_update_cannot_set_a_date(field: str):
    with pytest.raises(ValidationError):
        schemas.InstanceChanges.model_validate({field: '2027-01-02'})


@pytest.mark.parametrize(
    ('due_rule', 'parsed'),
    [
        ({'kind': 'same_day'}, schemas.SameDay()),
        ({'kind': 'window', 'length': 'P7D'}, schemas.DueWindow(length=CalendarDuration(days=7))),
        ({'kind': 'no_deadline'}, schemas.NoDeadline()),
    ],
    ids=['same day', 'window', 'no deadline'],
)
def test_a_preview_takes_each_due_rule(due_rule: dict[str, str], parsed: schemas.DueRule):
    body = {
        'schedule': {'kind': 'calendar', 'pattern': 'FREQ=DAILY', 'starts': '2027-01-02'},
        'due_rule': due_rule,
        'day': '2027-01-02',
    }

    request = schemas.SchedulePreviewRequest.model_validate(body)

    assert type(request.due_rule) is type(parsed)
    assert request.due_rule == parsed


def test_a_calendar_schedule_needs_no_start():
    assert schemas.CalendarSchedule.model_validate({'pattern': 'FREQ=DAILY'}).starts is None


@pytest.mark.parametrize(
    ('value', 'parsed'), [('09:05', clock_time(9, 5)), ('23:59:58', clock_time(23, 59, 58))], ids=['HH:MM', 'seconds']
)
def test_a_schedule_takes_a_time_of_day(value: str, parsed: clock_time):
    schedule = schemas.AfterCompletionSchedule.model_validate({'interval': 'P1D', 'time': value})

    assert schedule.time == parsed


@pytest.mark.parametrize(
    ('schema', 'body'),
    [
        (schemas.Alarm, {'before_due': 'P1M'}),
        (schemas.OffsetDue, {'offset': 'P1M'}),
        (schemas.DueWindow, {'length': 'P1M'}),
    ],
    ids=['alarm', 'offset', 'due window'],
)
def test_only_an_interval_takes_months(schema: type[schemas.Schema], body: dict[str, str]):
    with pytest.raises(ValidationError):
        schema.model_validate(body)


@pytest.mark.parametrize('value', ['09:00Z', '09:00:00+01:00', '09:00:00.5', '09', '24:00', 3600])
def test_another_schedule_time_is_refused(value: object):
    with pytest.raises(ValidationError):
        schemas.AfterCompletionSchedule.model_validate({'interval': 'P1D', 'time': value})


@pytest.mark.parametrize(
    ('schema', 'body'),
    [(schemas.CreateAction, {}), (schemas.UpdateAction, {'changes': {}})],
    ids=['create', 'update'],
)
@pytest.mark.parametrize('template', [{}, {'template_id': None}], ids=['absent', 'null'])
def test_an_action_may_leave_its_template_out(
    schema: type[schemas.CreateAction | schemas.UpdateAction], body: dict[str, object], template: dict[str, None]
):
    assert schema.model_validate(body | template).template_id is None


def test_an_offset_cannot_be_negative():
    with pytest.raises(ValidationError):
        schemas.OffsetDue.model_validate({'offset': '-PT1H'})


def test_an_offset_may_be_zero():
    assert schemas.OffsetDue.model_validate({'offset': 'PT0S'}).offset == CalendarDuration()


@pytest.mark.parametrize('members', [[], ['dan', 'sam', 'dan']], ids=['nobody', 'a member twice'])
def test_a_rotation_names_distinct_members(members: list[str]):
    with pytest.raises(ValidationError):
        schemas.RotationAssignee.model_validate({'members': members})
