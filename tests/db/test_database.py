"""Signing in, sessions and the member list."""

import hashlib
import re
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pytest

from calcify.db import Database, Identity, NoSuchMember
from calcify.db.schema import MIGRATIONS, open_database
from calcify.model.tasks import Member
from tests.support.clock import Clock

DAY = timedelta(days=1).total_seconds()


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / 'calcify.db'


@pytest.fixture
def database(path: Path, clock: Clock) -> Iterator[Database]:
    with closing(Database(path, clock=clock)) as database:
        yield database


def test_members_and_sessions_are_kept_when_the_database_is_opened_again(path: Path):
    with closing(Database(path)) as database:
        token = database.sign_in(Identity('sub-1', 'Dan')).token

    with closing(Database(path)) as database:
        assert database.member_for_token(token) == Member('dan', 'Dan')
        assert database.members() == (Member('dan', 'Dan'),)


def test_a_second_sign_in_gives_a_new_token_for_the_same_unchanged_member(database: Database):
    first = database.sign_in(Identity('sub-1', 'Dan', 'dan')).token
    second = database.sign_in(Identity('sub-1', 'Daniel', 'daniel')).token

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
        ('Yamada', '山田', 'yamada', 'Yamada'),
        ('Dan', '@example.com', 'dan', 'Dan'),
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
    token = database.sign_in(Identity('sub-1', name, preferred_username)).token

    assert database.member_for_token(token) == Member(member_id, member_name)
    assert re.fullmatch('[a-z0-9-]+', member_id)


def test_a_blank_claim_is_missing():
    assert Identity('s', ' ', '') == Identity('s', name=None, preferred_username=None)


def test_a_member_with_no_claims_takes_its_numbered_id_as_its_name(database: Database):
    _ = database.sign_in(Identity('sub-1'))
    token = database.sign_in(Identity('sub-2')).token

    assert database.member_for_token(token) == Member('member-2', 'member-2')


def test_threads_signing_in_one_new_sub_make_one_member(database: Database):
    threads = 16
    barrier = threading.Barrier(threads)

    def sign_in(_: int) -> str:
        _ = barrier.wait(timeout=10)
        return database.sign_in(Identity('sub-1', 'Dan')).token

    with ThreadPoolExecutor(threads) as pool:
        tokens = list(pool.map(sign_in, range(threads)))

    assert database.members() == (Member('dan', 'Dan'),)
    assert len(set(tokens)) == threads
    assert {database.member_for_token(token) for token in tokens} == {Member('dan', 'Dan')}


def test_a_session_ends_90_days_after_sign_in_however_much_it_is_used(database: Database, clock: Clock):
    token = database.sign_in(Identity('sub-1', 'Dan')).token

    clock.now += 90 * DAY - 1
    assert database.member_for_token(token) == Member('dan', 'Dan')
    clock.now += 1

    assert database.member_for_token(token) is None


def test_signing_in_deletes_expired_sessions(database: Database, clock: Clock):
    expired = database.sign_in(Identity('sub-1', 'Dan')).token
    clock.now += 90 * DAY
    _ = database.sign_in(Identity('sub-2', 'Sam'))

    # Only a deleted session stays gone when the clock is turned back.
    clock.now -= DAY

    assert database.member_for_token(expired) is None


def test_ending_a_session_leaves_the_members_other_one(database: Database):
    ended = database.sign_in(Identity('sub-1', 'Dan')).token
    other = database.sign_in(Identity('sub-1', 'Dan')).token

    database.end_session(ended)
    database.end_session(ended)
    database.end_session('never-issued')

    assert database.member_for_token(ended) is None
    assert database.member_for_token(other) == Member('dan', 'Dan')


def test_the_token_is_not_stored(database: Database, path: Path):
    token = database.sign_in(Identity('sub-1', 'Dan')).token

    files = list(path.parent.iterdir())

    assert path in files
    assert all(token.encode() not in file.read_bytes() for file in files)


def test_a_database_from_before_removal_keeps_its_members_and_sessions(path: Path, clock: Clock):
    with closing(open_database(path, MIGRATIONS[:1])) as connection:
        _ = connection.execute("INSERT INTO members VALUES ('dan', 'sub-1', 'Dan'), ('sam', 'sub-2', 'Sam')")
        _ = connection.execute(
            "INSERT INTO sessions VALUES (?, 'dan', ?)", (hashlib.sha256(b'old-token').digest(), clock.now + DAY)
        )

    with closing(Database(path, clock=clock)) as database:
        assert database.members() == (Member('dan', 'Dan'), Member('sam', 'Sam'))
        assert database.member_for_token('old-token') == Member('dan', 'Dan')


def test_removing_a_member_ends_their_sessions_and_nobody_elses(database: Database):
    first = database.sign_in(Identity('sub-1', 'Dan')).token
    second = database.sign_in(Identity('sub-1', 'Dan')).token
    other = database.sign_in(Identity('sub-2', 'Sam')).token

    assert database.remove_member('dan') == Member('dan', 'Dan')

    assert database.members() == (Member('sam', 'Sam'),)
    assert database.member_for_token(first) is None
    assert database.member_for_token(second) is None
    assert database.member_for_token(other) == Member('sam', 'Sam')


def test_renaming_a_member_keeps_the_id(database: Database):
    token = database.sign_in(Identity('sub-1', 'Dan')).token

    assert database.rename_member('dan', 'Daniel') == Member('dan', 'Daniel')

    assert database.members() == (Member('dan', 'Daniel'),)
    assert database.member_for_token(token) == Member('dan', 'Daniel')


@pytest.mark.parametrize('member_id', ['nobody', 'dan'])
def test_only_a_current_member_can_be_renamed_or_removed(database: Database, member_id: str):
    _ = database.sign_in(Identity('sub-1', 'Dan'))
    _ = database.remove_member('dan')

    with pytest.raises(NoSuchMember):
        _ = database.rename_member(member_id, 'Daniel')
    with pytest.raises(NoSuchMember):
        _ = database.remove_member(member_id)

    assert issubclass(NoSuchMember, LookupError)
    assert database.sign_in(Identity('sub-1')).member == Member('dan', 'Dan')


def test_signing_in_after_a_rename_keeps_the_new_name(database: Database):
    _ = database.sign_in(Identity('sub-1', 'Dan'))
    _ = database.rename_member('dan', 'Daniel')

    assert database.sign_in(Identity('sub-1', 'Dan')).member == Member('dan', 'Daniel')
    assert database.members() == (Member('dan', 'Daniel'),)


def test_a_sign_in_joins_only_someone_who_is_not_a_current_member(database: Database):
    assert database.sign_in(Identity('sub-1', 'Dan')).joined
    assert not database.sign_in(Identity('sub-1', 'Dan')).joined

    _ = database.remove_member('dan')

    assert database.sign_in(Identity('sub-1', 'Dan')).joined
    assert not database.sign_in(Identity('sub-1', 'Dan')).joined


def test_a_removed_member_comes_back_as_they_were_but_their_old_sessions_do_not(database: Database):
    old = [database.sign_in(Identity('sub-1', 'Dan')).token for _ in range(2)]
    _ = database.rename_member('dan', 'Daniel')
    _ = database.remove_member('dan')

    back = database.sign_in(Identity('sub-1', 'Dan'))

    assert back.member == Member('dan', 'Daniel')
    assert database.members() == (Member('dan', 'Daniel'),)
    assert database.member_for_token(back.token) == Member('dan', 'Daniel')
    assert [database.member_for_token(token) for token in old] == [None, None]


def test_a_removed_id_stays_retired_when_the_database_is_opened_again(path: Path):
    with closing(Database(path)) as database:
        _ = database.sign_in(Identity('sub-1', 'Dan'))
        _ = database.remove_member('dan')

    with closing(Database(path)) as database:
        assert database.members() == ()
        assert database.sign_in(Identity('sub-2', 'Dan')).member == Member('dan-2', 'Dan')
        # The removed row still has its sub.
        assert database.sign_in(Identity('sub-1', 'Dan')).member == Member('dan', 'Dan')
