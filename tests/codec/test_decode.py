from dataclasses import replace
from datetime import UTC, date, datetime
from itertools import permutations
from zoneinfo import ZoneInfo

import pytest

from calcify.codec import NoTask, UnreadableTask
from calcify.model.tasks import Task, TaskState, TaskStatus
from tests.codec.ics import (
    HOUSEHOLD,
    alarm_before,
    calendar,
    half_broken_zone_vtodo,
    lines,
    named,
    read,
    sample,
    save,
    vtodo,
)


def custom_zone_vtodo(offset: str | None, tzid: str = 'Office') -> str:
    vtimezone = [
        'BEGIN:VTIMEZONE',
        f'TZID:{tzid}',
        'BEGIN:STANDARD',
        'DTSTART:19700101T000000',
        f'TZOFFSETFROM:{offset}',
        f'TZOFFSETTO:{offset}',
        'END:STANDARD',
        'END:VTIMEZONE',
    ]
    due = f'DUE;TZID={tzid}:20261205T120000'
    return calendar(*(vtimezone if offset else []), 'BEGIN:VTODO', 'UID:abc', due, 'END:VTODO')


def test_every_native_field_and_calcify_property_is_read():
    assert read(sample('every-field')) == Task(
        list_id='home',
        uid='6f9c2a1e-3b7d-4c58-9e02-1a5f8d4b7c31',
        etag='"etag-1"',
        summary='Water the plants, all of them',
        description='Front room first; then the porch.\nUse the green can.',
        start=date(2026, 12, 4),
        due=datetime(2026, 12, 5, 18, tzinfo=ZoneInfo('America/New_York')),
        status=TaskStatus.COMPLETED,
        completed=datetime(2026, 12, 5, 22, 15, tzinfo=UTC),
        priority=5,
        categories=('home', 'garden'),
        template_id='water-plants',
        prev_uid='0b1d7e44-aaaa-4c11-8f6a-2d9b5e0c7a90',
        assignee='dan',
        state=TaskState.BLOCKED,
        blocked_reason='Waiting for a hose, due Friday',
    )


def test_absent_properties_read_as_defaults():
    assert read(sample('title-only')) == Task(list_id='home', uid='title-only', etag='"etag-1"', summary='Buy milk')


def test_a_task_without_a_summary_is_read_with_an_empty_one():
    assert read(vtodo('DUE:20261205')).summary == ''


def test_a_timed_reminder_is_read_with_its_alarm():
    due = datetime(2026, 12, 3, 9, tzinfo=ZoneInfo('America/Los_Angeles'))

    assert read(sample('reminders-timed')) == Task(
        list_id='home',
        uid='3E1F0C7A-91B4-4D2E-A5C3-7F0B9E6D2A18',
        etag='"etag-1"',
        summary='Call the dentist',
        start=due,
        due=due,
        alarm=alarm_before('PT0S'),
    )


LOS_ANGELES = ZoneInfo('America/Los_Angeles')
# one test task as Reminders (iOS 27.3.1) left it after each action on it
RENAMED = Task(
    list_id='home',
    uid='1798744432439-ypzmuzup1@tsdav-mcp',
    etag='"etag-1"',
    summary='calcify phase 0 test edited',
    description='Test task for the phase 0 Reminders checks. Safe to ignore; it is deleted at the end.',
    template_id='phase0-template',
    prev_uid='phase0-previous-task',
    assignee='phase0-member',
)
DUE_SET = replace(
    RENAMED,
    start=datetime(2027, 1, 1, 9, tzinfo=LOS_ANGELES),
    due=datetime(2027, 1, 1, 9, tzinfo=LOS_ANGELES),
    alarm=alarm_before('PT0S'),
)
COMPLETED = replace(DUE_SET, status=TaskStatus.COMPLETED, completed=datetime(2026, 12, 31, 19, 16, 9, tzinfo=UTC))


@pytest.mark.parametrize(
    ('name', 'expected'),
    [('renamed', RENAMED), ('due-set', DUE_SET), ('completed', COMPLETED), ('reopened', DUE_SET)],
)
def test_a_captured_reminder_is_read(name: str, expected: Task):
    task = read(sample(f'reminders-captured-{name}'))

    assert task == expected
    for value in (task.start, task.due):
        assert not isinstance(value, datetime) or value.tzinfo == LOS_ANGELES


def test_the_vtodo_without_a_recurrence_id_is_read_and_its_rrule_ignored():
    task = read(sample('reminders-repeating'))

    assert (task.summary, task.due, task.status) == ('Bins out', date(2026, 12, 1), TaskStatus.NEEDS_ACTION)


def test_the_first_vtodo_is_read_when_all_have_a_recurrence_id():
    ics = calendar(
        *('BEGIN:VTODO', 'UID:abc', 'RECURRENCE-ID:20261201T000000Z', 'SUMMARY:first', 'END:VTODO'),
        *('BEGIN:VTODO', 'UID:abc', 'RECURRENCE-ID:20261208T000000Z', 'SUMMARY:second', 'END:VTODO'),
    )

    assert read(ics).summary == 'first'


@pytest.mark.parametrize(
    'params_and_value',
    [';VALUE=DATE:20261205', ':20261205', ';TZID=Europe/Berlin:20261205'],
)
def test_all_day_due_and_start_are_days(params_and_value: str):
    task = read(vtodo(f'DTSTART{params_and_value}', f'DUE{params_and_value}'))

    for value in (task.start, task.due):
        assert type(value) is date
        assert value == date(2026, 12, 5)


@pytest.mark.filterwarnings('ignore::icalendar.error.GloballyUniqueTZIDGuessed')
@pytest.mark.parametrize(
    ('params_and_value', 'zone', 'instant'),
    [
        (':20261205T120000Z', 'UTC', datetime(2026, 12, 5, 12, tzinfo=UTC)),
        (';TZID=Europe/Berlin:20261205T120000', 'Europe/Berlin', datetime(2026, 12, 5, 11, tzinfo=UTC)),
        (
            ';TZID=/freeassociation.sourceforge.net/Europe/Berlin:20261205T120000',
            'Europe/Berlin',
            datetime(2026, 12, 5, 11, tzinfo=UTC),
        ),
        (';TZID=W. Europe Standard Time:20261205T120000', 'Europe/Berlin', datetime(2026, 12, 5, 11, tzinfo=UTC)),
        (':20261205T120000', 'America/Chicago', datetime(2026, 12, 5, 18, tzinfo=UTC)),
        (';TZID=Nowhere/Special:20261205T120000', 'America/Chicago', datetime(2026, 12, 5, 18, tzinfo=UTC)),
    ],
)
def test_timed_values_are_aware_in_a_zoneinfo(params_and_value: str, zone: str, instant: datetime):
    task = read(vtodo(f'DTSTART{params_and_value}', f'DUE{params_and_value}', f'COMPLETED{params_and_value}'))

    for value in (task.start, task.due, task.completed):
        assert isinstance(value, datetime)
        assert value.tzinfo == ZoneInfo(zone)
        assert value == instant


def test_a_custom_vtimezone_gives_the_same_instant_in_the_household_timezone():
    due = read(custom_zone_vtodo('+0300')).due

    assert isinstance(due, datetime)
    assert due.tzinfo == HOUSEHOLD
    assert due == datetime(2026, 12, 5, 9, tzinfo=UTC)


def test_custom_timezones_do_not_leak_between_objects():
    objects = {
        custom_zone_vtodo('+0300'): datetime(2026, 12, 5, 9, tzinfo=UTC),
        custom_zone_vtodo('+0500'): datetime(2026, 12, 5, 7, tzinfo=UTC),
        custom_zone_vtodo(None): datetime(2026, 12, 5, 18, tzinfo=UTC),
        custom_zone_vtodo('junk'): datetime(2026, 12, 5, 18, tzinfo=UTC),
    }

    for order in permutations(objects):
        assert [read(ics).due for ics in order] == [objects[ics] for ics in order]


@pytest.mark.parametrize(
    ('tzid', 'due'),
    [
        pytest.param('Europe/Berlin', datetime(2026, 12, 5, 12, tzinfo=ZoneInfo('Europe/Berlin')), id='IANA'),
        pytest.param('Office', datetime(2026, 12, 5, 12, tzinfo=HOUSEHOLD), id='unknown'),
    ],
)
def test_a_due_in_a_broken_vtimezone_is_read_as_without_it(tzid: str, due: datetime):
    read_due = read(custom_zone_vtodo('junk', tzid)).due

    assert isinstance(read_due, datetime)
    assert (read_due, read_due.tzinfo) == (due, due.tzinfo)


@pytest.mark.parametrize(
    ('good', 'bad'),
    [
        ('TZOFFSETTO:+0300', 'TZOFFSETTO:'),
        ('TZOFFSETTO:+0300', 'X-NO-OFFSET:+0300'),
        ('TZOFFSETFROM:+0300', 'TZOFFSETFROM:junk'),
        ('DTSTART:19700101T000000', 'DTSTART:junk'),
        ('DTSTART:19700101T000000', 'DTSTART:19700101T000000\r\nRRULE:junk'),
        ('DTSTART:19700101T000000', 'DTSTART:19700101T000000\r\nRDATE:junk'),
    ],
)
def test_a_vtimezone_that_gives_no_offset_falls_back_to_the_household(good: str, bad: str):
    ics = custom_zone_vtodo('+0300').replace(good, bad)

    assert read(ics).due == datetime(2026, 12, 5, 12, tzinfo=HOUSEHOLD)


@pytest.mark.parametrize(
    ('good', 'bad', 'start', 'duration', 'due'),
    [
        pytest.param(
            'TZOFFSETFROM:+0300',
            'TZOFFSETFROM:+9999',
            '20260705T120000',
            'PT2H',
            datetime(2026, 7, 5, 10, tzinfo=UTC),
            id='the way back from UTC fails',
        ),
        # 12:00 at +0300 is 03:00 in Chicago, and 200 days later there it is daylight time
        pytest.param(
            'TZOFFSETTO:+0400',
            'TZOFFSETTO:+9999',
            '20261205T120000',
            'P200D',
            datetime(2027, 6, 23, 8, tzinfo=UTC),
            id='the days land in the broken season',
        ),
    ],
)
def test_a_duration_reaching_a_broken_part_of_a_vtimezone_does_not_hide_the_task(
    good: str, bad: str, start: str, duration: str, due: datetime
):
    ics = half_broken_zone_vtodo(good, bad, f'DTSTART;TZID=Office:{start}', f'DURATION:{duration}')

    assert read(ics).due == due


@pytest.mark.parametrize('bad_line', ['LAST-MODIFIED:', 'TZURL:', 'COMMENT:'])
def test_a_harmless_malformed_value_leaves_the_vtimezone_usable(bad_line: str):
    ics = custom_zone_vtodo('+0300').replace('TZID:Office', f'TZID:Office\r\n{bad_line}')

    assert read(ics).due == datetime(2026, 12, 5, 9, tzinfo=UTC)


@pytest.mark.parametrize(
    'ics',
    [
        pytest.param(custom_zone_vtodo('junk'), id='broken offset'),
        pytest.param(
            custom_zone_vtodo('+0300').replace('TZID:Office', 'TZID:Office\r\nLAST-MODIFIED:'), id='empty LAST-MODIFIED'
        ),
    ],
)
def test_saving_keeps_a_broken_vtimezone_as_written(ics: str):
    changed = replace(read(ics), summary='New')

    saved = save(ics, changed)

    assert read(saved) == changed
    start, end = ics.index('BEGIN:VTIMEZONE'), ics.index('END:VTIMEZONE')
    assert ics[start:end] in saved


@pytest.mark.filterwarnings('ignore::icalendar.error.GloballyUniqueTZIDGuessed')
def test_named_zone_lookups_do_not_leak_between_objects():
    objects = {
        custom_zone_vtodo(None, '/example.org/Europe/Berlin'): datetime(2026, 12, 5, 11, tzinfo=UTC),
        custom_zone_vtodo('-0900', 'example.org/Europe/Berlin'): datetime(2026, 12, 5, 21, tzinfo=UTC),
        custom_zone_vtodo(None, 'example.org/Europe/Berlin'): datetime(2026, 12, 5, 18, tzinfo=UTC),
    }

    for order in permutations(objects):
        assert [read(ics).due for ics in order] == [objects[ics] for ics in order]


@pytest.mark.parametrize(
    ('lines', 'status'),
    [
        ((), TaskStatus.NEEDS_ACTION),
        (('COMPLETED:20261205T120000Z',), TaskStatus.COMPLETED),
        (('STATUS:IN-PROCESS',), TaskStatus.NEEDS_ACTION),
        (('STATUS:PAUSED',), TaskStatus.NEEDS_ACTION),
        (('STATUS:PAUSED', 'COMPLETED:20261205T120000Z'), TaskStatus.COMPLETED),
        (('STATUS:COMPLETED',), TaskStatus.COMPLETED),
        (('STATUS:CANCELLED',), TaskStatus.CANCELLED),
    ],
)
def test_status(lines: tuple[str, ...], status: TaskStatus):
    assert read(vtodo(*lines)).status == status


def test_an_open_status_keeps_the_completed_time():
    task = read(vtodo('STATUS:NEEDS-ACTION', 'COMPLETED:20261205T120000Z'))

    assert task.status == TaskStatus.NEEDS_ACTION
    assert task.completed == datetime(2026, 12, 5, 12, tzinfo=UTC)


def test_completed_given_as_a_day_is_midnight_in_the_household_timezone():
    completed = read(vtodo('COMPLETED;VALUE=DATE:20261205')).completed

    assert completed == datetime(2026, 12, 5, tzinfo=HOUSEHOLD)
    assert completed is not None and completed.tzinfo == HOUSEHOLD


@pytest.mark.parametrize(('written', 'priority'), [('0', 0), ('9', 9), ('10', 0), ('-1', 0)])
def test_priority_outside_the_range_is_undefined(written: str, priority: int):
    assert read(vtodo(f'PRIORITY:{written}')).priority == priority


@pytest.mark.parametrize('params', ['', ';VALUE=TEXT'])
def test_category_lines_combine_in_order_without_empty_values(params: str):
    task = read(vtodo(rf'CATEGORIES{params}:b\,c,,a', f'CATEGORIES{params}:', f'CATEGORIES{params}:d'))

    assert task.categories == ('b,c', 'a', 'd')


def test_empty_calcify_properties_are_none():
    task = read(vtodo('X-CALCIFY-TEMPLATE:', 'X-CALCIFY-PREV:', 'X-CALCIFY-ASSIGNEE:'))

    assert (task.summary, task.template_id, task.prev_uid, task.assignee) == ('', None, None, None)


@pytest.mark.parametrize('params', ['', ';VALUE=TEXT'])
def test_calcify_properties_are_read_without_unescaping(params: str):
    assert read(vtodo(rf'X-CALCIFY-ASSIGNEE{params}:a\,b')).assignee == r'a\,b'


def test_the_first_of_a_repeated_property_wins():
    task = read(vtodo('SUMMARY:one', 'SUMMARY:two', 'DUE:20261205', 'DUE:20261206', 'PRIORITY:1', 'PRIORITY:2'))

    assert (task.summary, task.due, task.priority) == ('one', date(2026, 12, 5), 1)


@pytest.mark.parametrize(
    ('start', 'duration', 'due'),
    [
        ('DTSTART;VALUE=DATE:20261205', 'DURATION:P2D', date(2026, 12, 7)),
        ('DTSTART;VALUE=DATE:20261205', 'DURATION;VALUE=DURATION:P2D', date(2026, 12, 7)),
        ('DTSTART:20261205T120000Z', 'DURATION:P1DT2H30M', datetime(2026, 12, 6, 14, 30, tzinfo=UTC)),
        # Across the spring change: a day keeps the time of day, hours under a day are elapsed time.
        ('DTSTART:20270313T120000', 'DURATION:P1D', datetime(2027, 3, 14, 17, tzinfo=UTC)),
        ('DTSTART:20270314T013000', 'DURATION:PT1H', datetime(2027, 3, 14, 8, 30, tzinfo=UTC)),
        # noon CDT the day before the fall change: a day is to noon CST, 24 hours to 11:00 CST
        ('DTSTART;TZID=America/Chicago:20261031T120000', 'DURATION:P1D', datetime(2026, 11, 1, 18, tzinfo=UTC)),
        ('DTSTART;TZID=America/Chicago:20261031T120000', 'DURATION:PT24H', datetime(2026, 11, 1, 17, tzinfo=UTC)),
        ('DTSTART:20261205T120000Z', 'DURATION:-P1DT2H', datetime(2026, 12, 4, 10, tzinfo=UTC)),
        ('DTSTART;VALUE=DATE:20261205', 'DURATION:-P1DT2H', date(2026, 12, 4)),
        ('DTSTART;VALUE=DATE:20261031', 'DURATION:PT48H', date(2026, 11, 2)),
        ('DTSTART;VALUE=DATE:20261031', 'DURATION:P1DT2H', date(2026, 11, 1)),
    ],
)
def test_start_plus_duration_gives_the_due(start: str, duration: str, due: date):
    assert read(vtodo(start, duration)).due == due


UNREFERENCED_VTIMEZONE = calendar(
    *('BEGIN:VTIMEZONE', 'BEGIN:STANDARD', 'DTSTART:19700101T000000'),
    *('TZOFFSETFROM:+0100', 'TZOFFSETTO:+0100', 'END:STANDARD', 'END:VTIMEZONE'),
    *('BEGIN:VTODO', 'UID:abc', 'SUMMARY:x', 'END:VTODO'),
)
MALFORMED = [
    pytest.param(vtodo('SUMMARY:x', 'PRIORITY:high'), 'PRIORITY:high', id='PRIORITY'),
    pytest.param(vtodo('SUMMARY:x', 'PRIORITY:'), 'PRIORITY:', id='empty PRIORITY'),
    pytest.param(vtodo('SUMMARY:x', 'GEO:bad'), 'GEO:bad', id='GEO'),
    pytest.param(vtodo('SUMMARY:x', 'PERCENT-COMPLETE:x'), 'PERCENT-COMPLETE:x', id='PERCENT-COMPLETE'),
    pytest.param(vtodo('SUMMARY:x', 'LAST-MODIFIED:'), 'LAST-MODIFIED:', id='empty LAST-MODIFIED'),
    pytest.param(vtodo('SUMMARY:x', 'no colon here'), 'no colon here', id='a line without a value'),
    pytest.param(
        vtodo('SUMMARY:x', 'DUE:20261205', 'BEGIN:VALARM', 'ACTION:DISPLAY', 'TRIGGER:junk', 'END:VALARM'),
        'TRIGGER:junk',
        id='TRIGGER',
    ),
    pytest.param(
        vtodo('SUMMARY:x', 'BEGIN:VALARM', 'REPEAT:twice', 'END:VALARM'), 'REPEAT:twice', id='in a VALARM, unread'
    ),
    pytest.param(UNREFERENCED_VTIMEZONE, 'TZOFFSETTO:+0100', id='VTIMEZONE without a TZID'),
    *(
        pytest.param(
            UNREFERENCED_VTIMEZONE.replace('BEGIN:STANDARD', 'TZID:Office\r\nBEGIN:STANDARD').replace(good, bad),
            bad,
            id=f'unreferenced VTIMEZONE, {bad}',
        )
        for good, bad in (('TZOFFSETTO:+0100', 'TZOFFSETTO:junk'), ('END:STANDARD', 'LAST-MODIFIED:\r\nEND:STANDARD'))
    ),
]


@pytest.mark.parametrize(('ics', 'bad_line'), MALFORMED)
def test_a_malformed_value_does_not_hide_the_task(ics: str, bad_line: str):
    task = read(ics)

    assert (task.uid, task.summary, task.priority, task.alarm) == ('abc', 'x', 0, None)
    assert save(ics, task) == ics
    changed = replace(task, summary='New')
    saved = save(ics, changed)
    assert read(saved) == changed
    if not bad_line.startswith('LAST-MODIFIED'):  # any change stamps it anew
        assert bad_line in lines(saved)


def test_setting_a_priority_replaces_a_malformed_one():
    ics = vtodo('PRIORITY:high')

    task = replace(read(ics), priority=1)

    saved = save(ics, task)

    assert read(saved) == task
    assert named(saved, 'PRIORITY') == ['PRIORITY:1']


def test_a_malformed_duration_beside_a_due_is_ignored():
    assert read(vtodo('DTSTART:20261205', 'DUE:20261206', 'DURATION:soon')).due == date(2026, 12, 6)


@pytest.mark.parametrize(
    'ics',
    [
        pytest.param('', id='empty'),
        pytest.param('Dear diary', id='not iCalendar'),
        pytest.param('BEGIN:VCALENDAR\r\nBEGIN:VTODO\r\nUID:abc\r\n', id='cut off'),
        pytest.param(calendar('BEGIN:VTODO', 'SUMMARY:x', 'END:VTODO'), id='no UID'),
        pytest.param(calendar('BEGIN:VTODO', 'UID:', 'END:VTODO'), id='empty UID'),
        pytest.param(vtodo('DUE:tomorrow'), id='unparseable DUE'),
        pytest.param(vtodo('DTSTART:tomorrow'), id='unparseable DTSTART'),
        pytest.param(vtodo('COMPLETED:yesterday'), id='unparseable COMPLETED'),
        pytest.param(vtodo('DTSTART:20261205', 'DURATION:soon'), id='unparseable DURATION that gives the due'),
        pytest.param(vtodo('DUE:P1D'), id='DUE is a duration'),
        pytest.param(vtodo('DUE:20261305'), id='DUE is no day'),
        pytest.param(vtodo('DUE:2026-12-05'), id='DUE is an ISO 8601 day'),
        pytest.param(vtodo('DUE:2026-W50'), id='DUE is an ISO 8601 week'),
        pytest.param(vtodo('DUE:20261205T12000'), id='DUE is a digit short'),
        pytest.param(vtodo('DTSTART:99991231T000000Z', 'DURATION:P2D'), id='due out of range'),
    ],
)
def test_an_unreadable_object_raises_unreadable_task(ics: str):
    with pytest.raises(UnreadableTask):
        read(ics)


@pytest.mark.parametrize(
    'ics',
    [
        pytest.param(calendar(), id='empty calendar'),
        pytest.param(calendar('BEGIN:VEVENT', 'UID:abc', 'END:VEVENT'), id='event'),
    ],
)
def test_text_without_a_vtodo_raises_no_task(ics: str):
    with pytest.raises(NoTask):
        read(ics)


@pytest.mark.parametrize(
    'ics',
    [
        pytest.param('', id='empty'),
        pytest.param('Dear diary', id='not iCalendar'),
        pytest.param('BEGIN:VTODO\r\nUID:abc\r\nSUMMARY:x\r\nEND:VTODO\r\n', id='VTODO outside a VCALENDAR'),
        pytest.param('BEGIN:HELLO\r\nEND:HELLO\r\n', id='not a VCALENDAR'),
    ],
)
def test_text_that_is_not_a_calendar_is_more_than_no_task(ics: str):
    with pytest.raises(UnreadableTask) as raised:
        read(ics)

    assert type(raised.value) is UnreadableTask
