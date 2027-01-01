from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from calcify.codec import UnreadableTask, UnwritableTask, create, decode, update
from calcify.model.tasks import Task, TaskState, TaskStatus
from tests.codec.ics import (
    HOUSEHOLD,
    NOW,
    SAMPLES,
    STAMP,
    alarm_before,
    calendar,
    change,
    lines,
    named,
    read,
    sample,
    save,
    vtodo,
)

BERLIN = ZoneInfo('Europe/Berlin')
DAY = date(2026, 12, 5)
TIME = datetime(2026, 12, 5, 18, tzinfo=BERLIN)
# 01:30 comes twice in Chicago on 2026-11-01
FIRST_PASS = datetime(2026, 11, 1, 6, 30, tzinfo=UTC)
SECOND_PASS = datetime(2026, 11, 1, 7, 30, tzinfo=UTC)
AWKWARD = 'Ünïcode, semi; back\\slash \\N \\n\ttab\nnew line ' + 'é😀' * 60


def foreign() -> str:
    return sample('foreign-data')


def new(task: Task) -> str:
    return create(task, now=NOW, timezone=HOUSEHOLD)


def instant(value: object) -> datetime:
    assert isinstance(value, datetime)
    return value.astimezone(UTC)


def stamped(*names: str) -> list[str]:
    return [f'{name}:{STAMP}' for name in names]


@pytest.mark.parametrize('newline', ['\n', '\r\n'])
@pytest.mark.parametrize('name', sorted(path.stem for path in SAMPLES.glob('*.ics')))
def test_saving_a_task_as_read_changes_no_line(name: str, newline: str):
    ics = sample(name)

    assert save(ics.replace('\n', newline), read(ics)) == ics.replace('\n', '\r\n')


@pytest.mark.parametrize('newline', ['\n', '\r\n'])
def test_a_new_title_leaves_every_other_line_as_it_was(newline: str):
    ics = foreign()
    expected = (
        ics.replace('SUMMARY:Old title', 'SUMMARY:New title', 1)
        .replace('DTSTAMP:20261201T120000Z', f'DTSTAMP:{STAMP}', 1)
        .replace('LAST-MODIFIED:20261201T120000Z', f'LAST-MODIFIED:{STAMP}', 1)
    )

    saved = change(ics.replace('\n', newline), summary='New title')

    assert saved == expected.replace('\n', '\r\n')


@pytest.mark.parametrize('name', ['renamed', 'due-set', 'completed', 'reopened'])
def test_a_new_title_leaves_every_other_line_of_a_captured_reminder(name: str):
    ics = sample(f'reminders-captured-{name}')
    rewritten = {'SUMMARY': 'New title', 'DTSTAMP': STAMP, 'LAST-MODIFIED': STAMP}
    expected = [
        f'{key}:{rewritten[key]}' if (key := line.partition(':')[0]) in rewritten else line for line in ics.split('\n')
    ]
    task = replace(read(ics), summary='New title')

    saved = save(ics, task)

    assert read(saved) == task
    assert lines(saved) == expected


def test_missing_timestamps_are_added_and_sequence_is_left_alone():
    saved = change(vtodo('SEQUENCE:7'), summary='New')

    assert named(saved, 'DTSTAMP') + named(saved, 'LAST-MODIFIED') == stamped('DTSTAMP', 'LAST-MODIFIED')
    assert named(saved, 'SEQUENCE') == ['SEQUENCE:7']


@pytest.mark.parametrize(
    ('field', 'first', 'second', 'cleared'),
    [
        ('summary', 'One', AWKWARD, ''),
        ('description', '', AWKWARD, None),
        ('due', DAY, TIME, None),
        ('start', DAY, TIME, None),
        ('completed', datetime(2026, 12, 5, 12, tzinfo=UTC), TIME, None),
        ('priority', 1, 9, 0),
        ('categories', ('home',), (AWKWARD, 'a,b'), ()),
        ('template_id', 'water', r'back\slash "quoted": ' + 'x' * 100, None),
        ('prev_uid', 'abc', ' spaced ', None),
        ('assignee', 'dan', 'sam', None),
    ],
)
def test_a_field_can_be_set_changed_and_cleared(field: str, first: object, second: object, cleared: object):
    ics = vtodo()
    for value in (first, second, cleared):
        task = replace(read(ics), **{field: value})

        ics = save(ics, task)

        assert read(ics) == task


@pytest.mark.parametrize('status', TaskStatus)
def test_status_can_be_changed(status: TaskStatus):
    ics = vtodo('STATUS:IN-PROCESS' if status != TaskStatus.NEEDS_ACTION else 'STATUS:CANCELLED')

    task = replace(read(ics), status=status)

    saved = save(ics, task)

    assert named(saved, 'STATUS') == [f'STATUS:{status}']
    assert read(saved) == task


DONE_AT = datetime(2026, 12, 5, 12, tzinfo=UTC)
DONE = ('STATUS:COMPLETED', 'COMPLETED:20261205T120000Z', 'PERCENT-COMPLETE:100')
COMPLETE: dict[str, Any] = {'status': TaskStatus.COMPLETED, 'completed': DONE_AT}


@pytest.mark.parametrize(
    ('before', 'fields', 'status_lines'),
    [
        pytest.param(
            DONE,
            {'status': TaskStatus.NEEDS_ACTION, 'completed': None},
            ['STATUS:NEEDS-ACTION'],
            id='reopened',
        ),
        pytest.param(
            ('PERCENT-COMPLETE:50',),
            COMPLETE,
            ['STATUS:COMPLETED', 'COMPLETED:20261205T120000Z'],
            id='completed',
        ),
        pytest.param(
            ('STATUS:IN-PROCESS', 'PERCENT-COMPLETE:50'),
            COMPLETE,
            ['STATUS:COMPLETED', 'COMPLETED:20261205T120000Z'],
            id='in process, completed',
        ),
        pytest.param(
            ('STATUS:NEEDS-ACTION', 'PERCENT-COMPLETE:50'),
            {'status': TaskStatus.CANCELLED},
            ['STATUS:CANCELLED'],
            id='cancelled',
        ),
    ],
)
def test_a_new_status_removes_percent_complete(
    before: tuple[str, ...], fields: dict[str, Any], status_lines: list[str]
):
    ics = vtodo('SUMMARY:x', 'X-APPLE-SORT-ORDER:7', *before, 'DTSTAMP:20261201T120000Z')

    saved = change(ics, **fields)

    def others(text: str) -> list[str]:
        rewritten = ('STATUS:', 'COMPLETED:', 'PERCENT-COMPLETE:', 'DTSTAMP:', 'LAST-MODIFIED:')
        return [line for line in lines(text) if not line.startswith(rewritten)]

    assert not named(saved, 'PERCENT-COMPLETE')
    assert named(saved, 'STATUS') + named(saved, 'COMPLETED') == status_lines
    assert others(saved) == others(ics)


@pytest.mark.parametrize(
    ('before', 'fields'),
    [
        pytest.param(('PERCENT-COMPLETE;X-A=b:50',), {'summary': 'New'}, id='open, new summary'),
        pytest.param(DONE, {'summary': 'New'}, id='completed, new summary'),
        # STATUS is written here, though the status stays as it was
        pytest.param(('PERCENT-COMPLETE:50',), {'completed': DONE_AT}, id='open, completion time added'),
    ],
)
def test_percent_complete_is_kept_when_the_status_stays(before: tuple[str, ...], fields: dict[str, Any]):
    ics = vtodo(*before)

    saved = change(ics, **fields)

    assert named(saved, 'PERCENT-COMPLETE') == named(ics, 'PERCENT-COMPLETE')


def test_saving_as_read_keeps_percent_complete():
    ics = vtodo(*DONE)

    assert save(ics, read(ics)) == ics


def test_a_new_status_without_percent_complete_changes_only_what_it_writes():
    saved = change(vtodo('SUMMARY:x'), **COMPLETE)

    written = (*stamped('DTSTAMP', 'LAST-MODIFIED'), 'STATUS:COMPLETED', 'COMPLETED:20261205T120000Z')
    assert saved == vtodo('SUMMARY:x', *written)


def test_percent_complete_outside_the_tasks_own_lines_is_kept():
    ics = calendar(
        'BEGIN:VTODO',
        'UID:abc',
        'PERCENT-COMPLETE:50',
        'BEGIN:VALARM',
        'PERCENT-COMPLETE:25',
        'END:VALARM',
        'END:VTODO',
        'BEGIN:VTODO',
        'UID:abc',
        'RECURRENCE-ID:20261205T120000Z',
        'PERCENT-COMPLETE:75',
        'END:VTODO',
    )

    saved = change(ics, **COMPLETE)

    assert named(saved, 'PERCENT-COMPLETE') == ['PERCENT-COMPLETE:25', 'PERCENT-COMPLETE:75']


@pytest.mark.parametrize('line_break', ['\r\n', '\n', '\r'])
def test_a_line_break_in_text_starts_no_content_line(line_break: str):
    text = f'one{line_break}STATUS:CANCELLED'

    saved = change(vtodo(), summary=text, description=text)

    assert not named(saved, 'STATUS')
    assert (read(saved).summary, read(saved).description) == ('one\nSTATUS:CANCELLED',) * 2


DURATION = vtodo('SUMMARY:x', 'DTSTART:20261205T120000Z', 'DURATION:P2D')


@pytest.mark.parametrize(
    ('fields', 'due_lines'),
    [
        ({'start': datetime(2026, 12, 4, tzinfo=UTC)}, 1),
        ({'start': None}, 1),
        ({'due': datetime(2026, 12, 9, tzinfo=UTC)}, 1),
        ({'due': None}, 0),
    ],
)
def test_changing_due_or_start_replaces_a_duration(fields: dict[str, Any], due_lines: int):
    task = replace(read(DURATION), **fields)

    saved = save(DURATION, task)

    assert read(saved) == task
    assert not named(saved, 'DURATION')
    assert len(named(saved, 'DUE')) == due_lines


def test_a_new_title_keeps_a_duration():
    saved = change(DURATION, summary='New')

    assert named(saved, 'DURATION') == ['DURATION:P2D']
    assert not named(saved, 'DUE')


@pytest.mark.parametrize('status', [(), ('STATUS:PAUSED',)])
def test_status_is_written_when_completed_alone_would_change_it(status: tuple[str, ...]):
    completed_at = datetime(2026, 12, 5, 12, tzinfo=UTC)
    done = vtodo(*status, 'COMPLETED:20261205T120000Z')

    cleared = change(done, completed=None)
    set_while_open = change(vtodo(*status), completed=completed_at)

    assert (read(cleared).status, read(cleared).completed) == (TaskStatus.COMPLETED, None)
    assert (read(set_while_open).status, read(set_while_open).completed) == (TaskStatus.NEEDS_ACTION, completed_at)


def test_an_in_process_status_is_kept():
    saved = change(vtodo('STATUS:IN-PROCESS'), summary='New', completed=datetime(2026, 12, 5, tzinfo=UTC))

    assert named(saved, 'STATUS') == ['STATUS:IN-PROCESS']


@pytest.mark.parametrize(
    ('line', 'same_instant'),
    [
        ('DUE;TZID=Europe/Berlin:20261205T180000', datetime(2026, 12, 5, 17, tzinfo=UTC)),
        ('DUE;TZID=America/Chicago:20261101T013000', FIRST_PASS),
        ('DUE:20261101T073000Z', SECOND_PASS.astimezone(HOUSEHOLD)),
        ('DUE:20261101T073000Z', SECOND_PASS.astimezone(timezone(timedelta(hours=-6)))),
    ],
)
def test_the_same_instant_in_another_zone_is_no_change(line: str, same_instant: datetime):
    ics = vtodo(line)

    assert change(ics, due=same_instant) == ics


@pytest.mark.parametrize(
    ('due', 'line'),
    [
        (DAY, 'DUE;VALUE=DATE:20261205'),
        (TIME, 'DUE;TZID=Europe/Berlin:20261205T180000'),
        (datetime(2026, 12, 5, 18, tzinfo=UTC), 'DUE:20261205T180000Z'),
        (datetime(2026, 12, 5, 18, tzinfo=ZoneInfo('UTC')), 'DUE:20261205T180000Z'),
        (datetime(2026, 12, 5, 18, tzinfo=timezone(timedelta(hours=1))), 'DUE;TZID=America/Chicago:20261205T110000'),
        (FIRST_PASS.astimezone(timezone(timedelta(hours=-5))), 'DUE;TZID=America/Chicago:20261101T013000'),
        (FIRST_PASS.astimezone(HOUSEHOLD), 'DUE;TZID=America/Chicago:20261101T013000'),
        (SECOND_PASS.astimezone(timezone(timedelta(hours=-6))), 'DUE:20261101T073000Z'),
        (SECOND_PASS.astimezone(HOUSEHOLD), 'DUE:20261101T073000Z'),
    ],
)
def test_how_a_time_is_written(due: date, line: str):
    saved = change(vtodo(), due=due)

    assert named(saved, 'DUE') == [line]
    read_back = read(saved).due
    if isinstance(due, datetime):
        assert instant(read_back) == instant(due)
    else:
        assert read_back == due


def test_moving_to_the_other_pass_of_a_repeated_hour_is_a_change():
    first = change(vtodo(), due=FIRST_PASS.astimezone(HOUSEHOLD))

    second = change(first, due=SECOND_PASS.astimezone(HOUSEHOLD))

    assert instant(read(second).due) == SECOND_PASS


@pytest.mark.parametrize('ics', [vtodo(), foreign()], ids=['without a VTIMEZONE', 'with one'])
def test_a_named_zone_has_exactly_one_vtimezone(ics: str):
    saved = change(ics, start=TIME - timedelta(hours=1), due=TIME + timedelta(hours=1))

    assert named(saved, 'TZID') == ['TZID:Europe/Berlin']
    assert lines(saved).index('BEGIN:VTIMEZONE') < lines(saved).index('BEGIN:VTODO')


SUMMER_2027 = datetime(2027, 7, 1, 12, tzinfo=BERLIN)
SUMMER_2045 = datetime(2045, 7, 1, 12, tzinfo=BERLIN)


def by_its_vtimezone(ics: str) -> Task:
    """``ics`` read by a client that doesn't know the TZID, so only the VTIMEZONE gives the offset."""
    return read(ics.replace('Europe/Berlin', 'Custom/Zone'))


@pytest.mark.parametrize('due', [SUMMER_2027, SUMMER_2045, datetime(1960, 7, 1, 12, tzinfo=BERLIN)])
def test_a_written_vtimezone_covers_the_time(due: datetime):
    saved = change(vtodo(), due=due)
    created = new(Task(list_id='home', uid='abc', etag='"etag-1"', summary='x', due=due))

    for ics in (saved, created):
        assert instant(by_its_vtimezone(ics).due) == instant(due)


def test_a_written_vtimezone_covers_every_time_in_its_zone():
    task = by_its_vtimezone(change(vtodo(), start=SUMMER_2027, due=SUMMER_2045))

    assert (instant(task.start), instant(task.due)) == (instant(SUMMER_2027), instant(SUMMER_2045))


@pytest.mark.parametrize(
    'ics',
    [
        pytest.param(change(vtodo(), due=SUMMER_2027), id='calcify wrote it'),
        pytest.param(foreign(), id='another client wrote it'),
    ],
)
def test_a_vtimezone_that_does_not_cover_the_time_is_replaced(ics: str):
    saved = change(ics, due=SUMMER_2045)

    assert named(saved, 'TZID') == ['TZID:Europe/Berlin']
    assert instant(by_its_vtimezone(saved).due) == instant(SUMMER_2045)


@pytest.mark.parametrize('due', [TIME, TIME.replace(year=2030)])
def test_a_vtimezone_that_covers_the_time_is_kept(due: datetime):
    ics = foreign()
    vtimezone = lines(ics.replace('\n', '\r\n'))[3:11]

    saved = change(ics, due=due)

    assert instant(read(saved).due) == instant(due)
    assert lines(saved)[3:11] == vtimezone


def test_completed_is_written_in_utc():
    saved = change(vtodo(), completed=TIME)

    assert named(saved, 'COMPLETED') == ['COMPLETED:20261205T170000Z']


def test_several_category_lines_become_one_in_the_first_ones_place():
    ics = vtodo('CATEGORIES:a', 'SUMMARY:x', 'CATEGORIES:b')

    saved = change(ics, categories=('c', 'd'))

    assert lines(saved)[3:7] == ['UID:abc', 'CATEGORIES:c,d', 'SUMMARY:x', f'DTSTAMP:{STAMP}']


def test_a_new_property_goes_before_the_first_alarm():
    ics = vtodo('BEGIN:VALARM', 'ACTION:DISPLAY', 'TRIGGER:-PT1H', 'END:VALARM')

    saved = change(ics, summary='New')

    assert lines(saved)[4:8] == [*stamped('DTSTAMP', 'LAST-MODIFIED'), 'SUMMARY:New', 'BEGIN:VALARM']


UNWRITABLE: list[dict[str, Any]] = [
    *(
        {field: value}
        for field in ('template_id', 'prev_uid', 'assignee')
        for value in ('', 'a,b', 'a;b', 'a\nb', 'a\rb', 'a\tb', 'a\x00b', 'a\x7f')
    ),
    *(
        {field: value}
        for character in ('\x00', '\x0b', '\x7f')
        for field, value in (('summary', character), ('description', character), ('categories', (character,)))
    ),
    {'categories': ('a', '')},
    {'priority': -1},
    {'priority': 10},
    {'start': DAY, 'due': TIME},
    {'start': TIME, 'due': DAY},
    {'start': DAY, 'due': DAY - timedelta(days=1)},
    {'start': SECOND_PASS.astimezone(HOUSEHOLD), 'due': FIRST_PASS.astimezone(HOUSEHOLD)},
    {'alarm': alarm_before('PT1H')},
    {'due': DAY, 'alarm': alarm_before('-PT1S')},
    {'due': TIME.replace(microsecond=5)},
    {'due': TIME, 'start': TIME.replace(microsecond=5) - timedelta(days=1)},
    {'completed': TIME.replace(microsecond=5)},
    *(
        {field: value}
        for field in ('start', 'due')
        for year in (2101, 9999)
        for value in (DAY.replace(year=year), TIME.replace(year=year))
    ),
    # 2101 where it is written, the household's timezone
    {'due': datetime(2100, 12, 31, 23, tzinfo=timezone(timedelta(hours=-12)))},
    # no UTC form
    {'due': datetime(9999, 12, 31, 23, tzinfo=timezone(timedelta(hours=-12)))},
]


@pytest.mark.parametrize('fields', UNWRITABLE)
def test_a_value_that_cannot_be_written_is_refused(fields: dict[str, Any]):
    task = replace(read(vtodo()), **fields)

    with pytest.raises(UnwritableTask):
        save(vtodo(), task)
    with pytest.raises(UnwritableTask):
        new(task)


@pytest.mark.parametrize('field', ['start', 'due'])
@pytest.mark.parametrize('value', [date(2100, 12, 31), TIME.replace(year=2100)], ids=['day', 'time'])
def test_the_year_2100_can_be_written(field: str, value: date):
    task = replace(read(vtodo()), **{field: value})

    for ics in (save(vtodo(), task), new(task)):
        assert getattr(read(ics), field) == value
        assert len(ics) < 10_000


@pytest.mark.parametrize(
    'due',
    [
        'DUE;VALUE=DATE:99990701',
        'DUE;TZID=Europe/Berlin:99990701T120000',
        'DUE;TZID=America/New_York:99991231T230000',
    ],
)
def test_another_field_can_be_changed_beside_a_far_off_due(due: str):
    ics = vtodo(due)
    task = replace(read(ics), summary='New', status=TaskStatus.COMPLETED)

    saved = save(ics, task)

    assert read(saved) == task
    assert due in lines(saved)


def far_off(name: str) -> str:
    """A date with no UTC form, nor one in the household's timezone."""
    return f'{name};TZID=America/New_York:99991231T230000'


def test_a_start_can_be_set_beside_a_due_date_with_no_utc_form():
    ics = vtodo(far_off('DUE'))
    task = replace(read(ics), start=TIME)

    saved = save(ics, task)

    assert read(saved) == task
    assert far_off('DUE') in lines(saved)


def test_a_due_date_before_a_start_with_no_utc_form_is_refused():
    with pytest.raises(UnwritableTask, match='due is before start'):
        change(vtodo(far_off('DTSTART')), due=TIME)


# 9999-12-31T23:00Z has a UTC form, but none in a zone ahead of UTC
@pytest.mark.parametrize(
    ('due', 'household'),
    [(far_off('DUE'), HOUSEHOLD), ('DUE:99991231T230000Z', BERLIN)],
    ids=['no UTC form', 'no household form'],
)
def test_an_alarm_beside_a_far_off_due_is_refused(due: str, household: ZoneInfo):
    ics = vtodo(due)
    task = decode(ics, list_id='home', etag='"etag-1"', timezone=household)

    with pytest.raises(UnwritableTask, match='no alarm can be written'):
        update(ics, replace(task, alarm=alarm_before('P1D')), now=NOW, timezone=household)


def test_a_vtimezone_written_beside_a_far_off_due_stops_at_2100():
    ics = vtodo('DUE;TZID=Europe/Berlin:99990701T120000')

    saved = change(ics, start=TIME)

    assert read(saved).start == TIME
    assert 'BEGIN:VTIMEZONE' in lines(saved)
    assert len(saved) < 10_000


def test_update_refuses_another_uid():
    with pytest.raises(UnwritableTask):
        change(vtodo(), uid='other')


def test_update_refuses_to_clear_due_and_keep_the_alarm():
    ics = vtodo('DUE:20261205T180000Z', 'BEGIN:VALARM', 'ACTION:DISPLAY', 'TRIGGER;RELATED=END:PT0S', 'END:VALARM')

    with pytest.raises(UnwritableTask):
        change(ics, due=None)


@pytest.mark.parametrize('uid', ['', 'a\nb'])
def test_create_refuses_a_bad_uid(uid: str):
    with pytest.raises(UnwritableTask):
        new(Task(list_id='home', uid=uid, etag='', summary='x'))


@pytest.mark.parametrize(
    'bad_lines',
    [
        ('DTSTART;VALUE=DATE:20261205', 'DUE:20261201T120000Z'),
        ('DESCRIPTION:bell\x07', 'PRIORITY:12', 'X-CALCIFY-ASSIGNEE:a,b'),
    ],
)
def test_another_field_can_be_changed_beside_a_refused_value(bad_lines: tuple[str, ...]):
    saved = change(vtodo(*bad_lines), summary='New')

    assert set(bad_lines) <= set(lines(saved))


FULL = Task(
    list_id='home',
    uid='new, task',
    etag='"etag-1"',
    summary=AWKWARD,
    description=AWKWARD,
    start=TIME - timedelta(days=1),
    due=TIME,
    status=TaskStatus.COMPLETED,
    completed=datetime(2026, 12, 5, 17, tzinfo=UTC),
    priority=5,
    categories=('home', 'garden'),
    alarm=alarm_before('PT1H'),
    template_id='water',
    prev_uid='earlier',
    assignee='dan',
    state=TaskState.BLOCKED,
    blocked_reason=AWKWARD,
)


@pytest.mark.parametrize(
    'task',
    [
        Task(list_id='home', uid='abc', etag='"etag-1"', summary='Buy milk'),
        FULL,
        Task(list_id='home', uid='abc', etag='"etag-1"', summary='x', completed=datetime(2026, 12, 5, tzinfo=UTC)),
    ],
    ids=['title only', 'every field', 'open with completed'],
)
def test_create(task: Task):
    ics = new(task)

    assert read(ics) == task
    assert lines(ics)[:3] == ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//calcify//calcify//EN']
    assert (ics.count('BEGIN:VTODO'), named(ics, 'DTSTAMP')) == (1, stamped('DTSTAMP'))
    assert named(ics, 'STATUS') == [f'STATUS:{task.status}']


@pytest.mark.parametrize('ics', ['', calendar(), vtodo('DUE:tomorrow')])
def test_update_of_an_unreadable_object_raises_unreadable_task(ics: str):
    with pytest.raises(UnreadableTask):
        save(ics, read(vtodo()))
