from dataclasses import replace

import pytest

from calcify.model.kept_etags import KeptETags
from calcify.model.tasks import Task, TaskStatus

MADE = Task(list_id='chores', uid='bins', etag='"1"', summary='Bins')
WRITTEN = replace(MADE, etag='"2"')


def kept() -> KeptETags:
    """``MADE``, kept."""
    etags = KeptETags()
    etags.keep(MADE)
    return etags


def test_an_open_task_at_the_kept_etag_is_untouched():
    assert kept().is_untouched(MADE)


@pytest.mark.parametrize(
    'task',
    [
        replace(MADE, status=TaskStatus.COMPLETED),
        replace(MADE, status=TaskStatus.CANCELLED),
        WRITTEN,
        replace(MADE, list_id='errands'),
        replace(MADE, uid='another'),
    ],
    ids=['completed', 'cancelled', 'another ETag', 'another list', 'never kept'],
)
def test_any_other_task_is_not_untouched(task: Task):
    assert not kept().is_untouched(task)


def test_a_write_from_the_kept_etag_moves_it_on():
    etags = kept()

    etags.move_on(WRITTEN, changed_from=MADE.etag)

    assert etags.is_untouched(WRITTEN)
    assert not etags.is_untouched(MADE)


def test_a_write_from_another_etag_changes_nothing():
    etags = kept()

    etags.move_on(WRITTEN, changed_from='"theirs"')

    assert etags.is_untouched(MADE)
    assert not etags.is_untouched(WRITTEN)


def test_a_write_to_a_task_never_kept_keeps_nothing():
    etags = KeptETags()

    etags.move_on(WRITTEN, changed_from=MADE.etag)

    assert not etags.is_untouched(WRITTEN)


def test_a_forgotten_task_is_not_untouched():
    etags = kept()

    etags.forget(MADE)

    assert not etags.is_untouched(MADE)


def test_forgetting_a_task_never_kept_does_nothing():
    etags = kept()

    etags.forget(replace(MADE, uid='another'))

    assert etags.is_untouched(MADE)


def test_keeping_a_task_again_replaces_its_etag():
    etags = kept()

    etags.keep(WRITTEN)

    assert etags.is_untouched(WRITTEN)
    assert not etags.is_untouched(MADE)
