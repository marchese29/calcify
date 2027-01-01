"""A task's state, in ``X-CALCIFY-STATE``, and its blocked reason, in the first ``COMMENT``."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from calcify.codec import UnwritableTask, create
from calcify.model.tasks import Task, TaskState, TaskStatus
from tests.codec.ics import HOUSEHOLD, NOW, STAMP, change, read, save, vtodo

BLOCKED = 'X-CALCIFY-STATE:blocked'
IN_PROGRESS = 'X-CALCIFY-STATE:in-progress'
OLD_STAMP = '20261201T120000Z'
FOLDED = 'COMMENT:Theirs\\, folded over\r\n  two lines'
WITH_PARAMETER = 'COMMENT;LANGUAGE=en:Also theirs'


def stored(*lines: str) -> str:
    return vtodo(*lines, f'DTSTAMP:{OLD_STAMP}', f'LAST-MODIFIED:{OLD_STAMP}')


def written(*lines: str, added: Sequence[str] = ()) -> str:
    """``stored(*lines)`` after an edit that added the lines ``added``."""
    return vtodo(*lines, f'DTSTAMP:{STAMP}', f'LAST-MODIFIED:{STAMP}', *added)


@pytest.mark.parametrize(
    ('lines', 'state'),
    [
        pytest.param((IN_PROGRESS,), TaskState.IN_PROGRESS, id='in progress'),
        pytest.param((BLOCKED,), TaskState.BLOCKED, id='blocked'),
        pytest.param((), None, id='none'),
        pytest.param(('X-CALCIFY-STATE:waiting',), None, id='unknown'),
        pytest.param(('X-CALCIFY-STATE:BLOCKED',), None, id='upper case'),
        pytest.param(('X-CALCIFY-STATE:',), None, id='empty'),
    ],
)
def test_the_state_is_read(lines: tuple[str, ...], state: TaskState | None):
    assert read(vtodo(*lines)).state == state


@pytest.mark.parametrize(
    ('lines', 'reason'),
    [
        pytest.param(
            ('COMMENT:Waiting for a part\\, due Friday', 'COMMENT:Second'),
            'Waiting for a part, due Friday',
            id='the first of two',
        ),
        pytest.param(('COMMENT:', 'COMMENT:Second'), None, id='empty first'),
        pytest.param((), None, id='no comment'),
    ],
)
def test_the_reason_of_a_blocked_task_is_read(lines: tuple[str, ...], reason: str | None):
    assert read(vtodo(BLOCKED, *lines)).blocked_reason == reason


@pytest.mark.parametrize('lines', [(IN_PROGRESS,), (), ('X-CALCIFY-STATE:waiting',)])
def test_a_task_that_is_not_blocked_has_no_reason(lines: tuple[str, ...]):
    assert read(vtodo(*lines, 'COMMENT:Theirs')).blocked_reason is None


@pytest.mark.parametrize('status', ['COMPLETED', 'CANCELLED'])
def test_a_finished_task_keeps_its_state_and_reason(status: str):
    task = read(vtodo(f'STATUS:{status}', BLOCKED, 'COMMENT:No bags'))

    assert (task.state, task.blocked_reason) == (TaskState.BLOCKED, 'No bags')


@pytest.mark.parametrize(
    ('before', 'state', 'expected'),
    [
        *(
            pytest.param((), state, written('STATUS:IN-PROCESS', added=[f'X-CALCIFY-STATE:{state}']), id=f'set {state}')
            for state in TaskState
        ),
        pytest.param((BLOCKED,), TaskState.IN_PROGRESS, written('STATUS:IN-PROCESS', IN_PROGRESS), id='replaced'),
        pytest.param((IN_PROGRESS,), None, written('STATUS:IN-PROCESS'), id='removed'),
        pytest.param(
            ('X-CALCIFY-STATE:waiting',),
            TaskState.BLOCKED,
            written('STATUS:IN-PROCESS', BLOCKED),
            id='unknown replaced',
        ),
    ],
)
def test_a_new_state_writes_only_its_own_line(before: tuple[str, ...], state: TaskState | None, expected: str):
    saved = change(stored('STATUS:IN-PROCESS', *before), state=state)

    assert saved == expected
    assert read(saved).state == state


def test_an_unknown_state_survives_another_edit():
    saved = change(stored('SUMMARY:Old', 'X-CALCIFY-STATE:waiting'), summary='New')

    assert saved == written('SUMMARY:New', 'X-CALCIFY-STATE:waiting')


# by the reason the object held, as it is read, and the new one
@pytest.mark.parametrize(
    ('ics', 'state', 'reason', 'expected'),
    [
        pytest.param(
            stored(),
            TaskState.BLOCKED,
            'Ours, too',
            written(added=[BLOCKED, 'COMMENT:Ours\\, too']),
            id='none to text, no comment',
        ),
        pytest.param(
            stored(FOLDED),
            TaskState.BLOCKED,
            'Ours',
            written('COMMENT:Ours', FOLDED, added=[BLOCKED]),
            id='none to text, one comment',
        ),
        pytest.param(
            stored(WITH_PARAMETER, FOLDED),
            TaskState.BLOCKED,
            'Ours',
            written('COMMENT:Ours', WITH_PARAMETER, FOLDED, added=[BLOCKED]),
            id='none to text, two comments',
        ),
        pytest.param(
            stored(BLOCKED, 'COMMENT:', FOLDED),
            TaskState.BLOCKED,
            'Ours',
            written(BLOCKED, 'COMMENT:Ours', 'COMMENT:', FOLDED),
            id='none to text, empty first comment',
        ),
        pytest.param(
            stored(BLOCKED, FOLDED),
            TaskState.BLOCKED,
            'Ours',
            written(BLOCKED, 'COMMENT:Ours'),
            id='text to other text, one folded comment',
        ),
        pytest.param(
            stored(BLOCKED, WITH_PARAMETER, FOLDED),
            TaskState.BLOCKED,
            'Ours',
            written(BLOCKED, 'COMMENT:Ours', FOLDED),
            id='text to other text, two comments',
        ),
        pytest.param(
            stored(BLOCKED, WITH_PARAMETER),
            None,
            None,
            written(),
            id='text to none, one comment',
        ),
        pytest.param(
            stored(BLOCKED, FOLDED, WITH_PARAMETER),
            None,
            None,
            written(WITH_PARAMETER),
            id='text to none, two comments',
        ),
    ],
)
def test_a_new_reason_touches_only_the_first_comment(
    ics: str, state: TaskState | None, reason: str | None, expected: str
):
    task = replace(read(ics), state=state, blocked_reason=reason)

    saved = save(ics, task)

    assert saved == expected
    assert read(saved) == task


@pytest.mark.parametrize(
    'lines', [(BLOCKED, FOLDED, WITH_PARAMETER), (IN_PROGRESS, FOLDED)], ids=['blocked', 'not blocked']
)
def test_an_unchanged_reason_touches_no_comment(lines: tuple[str, ...]):
    saved = change(stored('SUMMARY:Old', *lines), summary='New')

    assert saved == written('SUMMARY:New', *lines)


def test_blocking_and_unblocking_gives_another_clients_comments_back():
    blocked = change(stored(FOLDED, WITH_PARAMETER), state=TaskState.BLOCKED, blocked_reason='Ours')

    unblocked = change(blocked, state=None, blocked_reason=None)

    assert unblocked == written(FOLDED, WITH_PARAMETER)


def test_blocking_without_a_reason_shows_another_clients_comment():
    saved = change(stored('COMMENT:Theirs'), state=TaskState.BLOCKED)

    assert saved == written('COMMENT:Theirs', added=[BLOCKED])
    assert read(saved).blocked_reason == 'Theirs'


def test_removing_the_reason_of_a_blocked_task_shows_the_next_comment():
    saved = change(stored(BLOCKED, 'COMMENT:Ours', 'COMMENT:Theirs'), blocked_reason=None)

    assert saved == written(BLOCKED, 'COMMENT:Theirs')
    assert read(saved).blocked_reason == 'Theirs'


DONE = 'COMPLETED:20261205T120000Z'


@pytest.mark.parametrize(
    ('before', 'fields', 'expected'),
    [
        pytest.param(
            ('STATUS:NEEDS-ACTION',),
            {'status': TaskStatus.COMPLETED, 'completed': datetime(2026, 12, 5, 12, tzinfo=UTC)},
            written('STATUS:COMPLETED', BLOCKED, 'COMMENT:Ours', added=[DONE]),
            id='completed',
        ),
        pytest.param(
            ('STATUS:COMPLETED', DONE),
            {'status': TaskStatus.NEEDS_ACTION, 'completed': None},
            written('STATUS:NEEDS-ACTION', BLOCKED, 'COMMENT:Ours'),
            id='reopened',
        ),
        pytest.param(
            ('STATUS:NEEDS-ACTION',),
            {'status': TaskStatus.CANCELLED},
            written('STATUS:CANCELLED', BLOCKED, 'COMMENT:Ours'),
            id='cancelled',
        ),
    ],
)
def test_a_new_status_touches_neither_property(before: tuple[str, ...], fields: dict[str, Any], expected: str):
    saved = change(stored(*before, BLOCKED, 'COMMENT:Ours'), **fields)

    assert saved == expected


@pytest.mark.parametrize(
    'task',
    [
        Task(list_id='home', uid='abc', etag='"etag-1"', summary='x', state=TaskState.IN_PROGRESS),
        Task(list_id='home', uid='abc', etag='"etag-1"', summary='x', state=TaskState.BLOCKED),
        Task(list_id='home', uid='abc', etag='"etag-1"', summary='x', state=TaskState.BLOCKED, blocked_reason='a;b'),
    ],
    ids=['in progress', 'blocked', 'blocked with a reason'],
)
def test_create_writes_the_state_and_reason(task: Task):
    assert read(create(task, now=NOW, timezone=HOUSEHOLD)) == task


@pytest.mark.parametrize(
    'fields',
    [
        pytest.param({'blocked_reason': 'Why'}, id='no state'),
        pytest.param({'state': TaskState.IN_PROGRESS, 'blocked_reason': 'Why'}, id='in progress'),
        pytest.param({'state': TaskState.BLOCKED, 'blocked_reason': ''}, id='empty'),
        pytest.param({'state': TaskState.BLOCKED, 'blocked_reason': 'bell\x07'}, id='control character'),
    ],
)
def test_a_reason_that_could_not_be_read_back_is_refused(fields: dict[str, Any]):
    task = replace(read(vtodo()), **fields)

    with pytest.raises(UnwritableTask):
        save(vtodo(), task)
    with pytest.raises(UnwritableTask):
        create(task, now=NOW, timezone=HOUSEHOLD)


@pytest.mark.parametrize('state', [None, TaskState.IN_PROGRESS])
def test_a_task_cannot_leave_blocked_and_keep_its_reason(state: TaskState | None):
    ics = stored(BLOCKED, 'COMMENT:Ours')

    with pytest.raises(UnwritableTask):
        change(ics, state=state)

    saved = change(ics, state=state, blocked_reason=None)
    assert saved == (written() if state is None else written(IN_PROGRESS))


def test_another_field_can_be_changed_beside_a_refused_reason():
    saved = change(stored('SUMMARY:Old', BLOCKED, 'COMMENT:bell\x07'), summary='New')

    assert saved == written('SUMMARY:New', BLOCKED, 'COMMENT:bell\x07')
