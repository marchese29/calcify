import pytest
from fastapi import status
from fastapi.testclient import TestClient
from pydantic import ValidationError
from pydantic.json_schema import JsonSchemaMode

from calcify.api import schemas
from calcify.model.duration import CalendarDuration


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
        '/lists/home/tasks/abc-123', json={'due': '2026-12-31T09:00:00'}, headers={'If-Match': '"etag-1"'}
    )

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
