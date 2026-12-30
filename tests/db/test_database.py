"""Signing in, sessions and the member list."""

import re
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pytest

from calcify.db import Database, Identity
from calcify.model.tasks import Member

DAY = timedelta(days=1).total_seconds()


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / 'calcify.db'


@pytest.fixture
def database(path: Path, clock: Clock) -> Iterator[Database]:
    with closing(Database(path, clock=clock)) as database:
        yield database


def test_members_and_sessions_are_kept_when_the_database_is_opened_again(path: Path):
    with closing(Database(path)) as database:
        token = database.sign_in(Identity('sub-1', 'Dan'))

    with closing(Database(path)) as database:
        assert database.member_for_token(token) == Member('dan', 'Dan')
        assert database.members() == (Member('dan', 'Dan'),)


def test_a_second_sign_in_gives_a_new_token_for_the_same_unchanged_member(database: Database):
    first = database.sign_in(Identity('sub-1', 'Dan', 'dan'))
    second = database.sign_in(Identity('sub-1', 'Daniel', 'daniel'))

    assert first != second
    assert database.member_for_token(first) == Member('dan', 'Dan')
    assert database.member_for_token(second) == Member('dan', 'Dan')
    assert database.members() == (Member('dan', 'Dan'),)


def test_identities_that_differ_only_in_sub_get_numbered_ids(database: Database):
    for sub in ('sub-1', 'sub-2', 'sub-3'):
        _ = database.sign_in(Identity(sub, 'Dan', 'dan'))

    assert database.members() == (Member('dan', 'Dan'), Member('dan-2', 'Dan'), Member('dan-3', 'Dan'))


@pytest.mark.parametrize(
    ('name', 'preferred_username', 'member_id', 'member_name'),
    [
        ('Dan', None, 'dan', 'Dan'),
        (None, 'dan@example.com', 'dan', 'dan@example.com'),
        ('Daniel Marsh', 'dan', 'dan', 'Daniel Marsh'),
        ('Zoë Müller', None, 'zoe-muller', 'Zoë Müller'),
        ('  Ann -- O’Neil!  ', None, 'ann-o-neil', '  Ann -- O’Neil!  '),
        ('山田太郎', None, 'member', '山田太郎'),
        ('Dan', '   ', 'dan', 'Dan'),
        ('  ', 'dan', 'dan', 'dan'),
        ('a' * 39 + ' bcd', None, 'a' * 39, 'a' * 39 + ' bcd'),
        ('b' * 60, None, 'b' * 40, 'b' * 60),
        (None, None, 'member', 'member'),
    ],
)
def test_id_and_name_from_claims(
    database: Database, name: str | None, preferred_username: str | None, member_id: str, member_name: str
):
    token = database.sign_in(Identity('sub-1', name, preferred_username))

    assert database.member_for_token(token) == Member(member_id, member_name)
    assert re.fullmatch('[a-z0-9-]+', member_id)


def test_a_blank_claim_is_missing():
    assert Identity('s', ' ', '') == Identity('s', name=None, preferred_username=None)


def test_a_member_with_no_claims_takes_its_numbered_id_as_its_name(database: Database):
    _ = database.sign_in(Identity('sub-1'))
    token = database.sign_in(Identity('sub-2'))

    assert database.member_for_token(token) == Member('member-2', 'member-2')


def test_threads_signing_in_one_new_sub_make_one_member(database: Database):
    threads = 16
    barrier = threading.Barrier(threads)

    def sign_in(_: int) -> str:
        _ = barrier.wait(timeout=10)
        return database.sign_in(Identity('sub-1', 'Dan'))

    with ThreadPoolExecutor(threads) as pool:
        tokens = list(pool.map(sign_in, range(threads)))

    assert database.members() == (Member('dan', 'Dan'),)
    assert len(set(tokens)) == threads
    assert {database.member_for_token(token) for token in tokens} == {Member('dan', 'Dan')}


def test_a_session_ends_90_days_after_sign_in_however_much_it_is_used(database: Database, clock: Clock):
    token = database.sign_in(Identity('sub-1', 'Dan'))

    clock.now += 90 * DAY - 1
    assert database.member_for_token(token) == Member('dan', 'Dan')
    clock.now += 1

    assert database.member_for_token(token) is None


def test_signing_in_deletes_expired_sessions(database: Database, clock: Clock):
    expired = database.sign_in(Identity('sub-1', 'Dan'))
    clock.now += 90 * DAY
    _ = database.sign_in(Identity('sub-2', 'Sam'))

    # Only a deleted session stays gone when the clock is turned back.
    clock.now -= DAY

    assert database.member_for_token(expired) is None


def test_ending_a_session_leaves_the_members_other_one(database: Database):
    ended = database.sign_in(Identity('sub-1', 'Dan'))
    other = database.sign_in(Identity('sub-1', 'Dan'))

    database.end_session(ended)
    database.end_session(ended)
    database.end_session('never-issued')

    assert database.member_for_token(ended) is None
    assert database.member_for_token(other) == Member('dan', 'Dan')


def test_the_token_is_not_stored(database: Database, path: Path):
    token = database.sign_in(Identity('sub-1', 'Dan'))

    files = list(path.parent.iterdir())

    assert path in files
    assert all(token.encode() not in file.read_bytes() for file in files)
