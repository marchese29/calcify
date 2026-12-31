from dataclasses import fields, replace
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from calcify.codec import create, decode
from calcify.model.duration import CalendarDuration
from calcify.model.instances import Copied, copied, new_instance, with_copied
from calcify.model.tasks import Alarm, DueDate, Task
from calcify.model.templates import NoSchedule, Template

LA = ZoneInfo('America/Los_Angeles')
ALARM = Alarm(CalendarDuration(seconds=3600))
TEMPLATE = Template(
    id='bins',
    summary='Bins out',
    description='Both of them',
    priority=5,
    categories=('house', 'outside'),
    alarm=ALARM,
    list_id='home',
    schedule=NoSchedule(),
    on_completed=(),
    apply_edits_to_open_instances=True,
)


def instance(due: DueDate | None) -> Task:
    return new_instance(TEMPLATE, uid='new', list_id='kitchen', due=due, assignee='dan', prev_uid='old')


def test_a_new_instance_is_an_open_task_with_the_fields_of_its_template():
    assert instance(date(2027, 1, 5)) == Task(
        list_id='kitchen',
        uid='new',
        etag='',
        summary='Bins out',
        description='Both of them',
        due=date(2027, 1, 5),
        priority=5,
        categories=('house', 'outside'),
        alarm=ALARM,
        template_id='bins',
        prev_uid='old',
        assignee='dan',
    )


def test_an_instance_with_no_due_date_has_no_alarm():
    assert instance(None).alarm is None


def test_every_copied_field_reaches_the_task():
    values = copied(TEMPLATE)
    task = with_copied(Task(list_id='kitchen', uid='new', etag='', summary='', due=date(2027, 1, 5)), values)

    # the type checker can't tell that a field of `Copied` is never applied
    for field in fields(Copied):
        assert getattr(task, field.name) == getattr(values, field.name), field.name


def test_only_the_alarm_is_applied_without_the_fields():
    task = Task(list_id='kitchen', uid='new', etag='', summary='Recycling', due=date(2027, 1, 5))

    assert with_copied(task, copied(TEMPLATE), fields=False) == replace(task, alarm=ALARM)


@pytest.mark.parametrize('due', [date(2027, 1, 5), datetime(2027, 1, 5, 19, 30, tzinfo=LA), None])
def test_the_codec_can_write_a_new_instance(due: DueDate | None):
    task = instance(due)

    ics = create(task, now=datetime(2027, 1, 1, tzinfo=UTC), timezone=LA)

    assert decode(ics, list_id=task.list_id, etag=task.etag, timezone=LA) == task
