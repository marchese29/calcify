"""Migrations, shown with their own list of steps."""

import sqlite3
import threading
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

from calcify.db import Database, Identity, NewerDatabaseError
from calcify.db.schema import Migration, open_database

FIRST: Migration = ('CREATE TABLE things (name TEXT NOT NULL)',)
SECOND: Migration = ('ALTER TABLE things ADD COLUMN size INTEGER NOT NULL DEFAULT 1',)


def _query(path: Path, sql: str, migrations: Sequence[Migration]) -> list[tuple[object, ...]]:
    with closing(open_database(path, migrations)) as connection:
        return connection.execute(sql).fetchall()


def _snapshot(path: Path) -> tuple[int, list[tuple[str]], list[tuple[str]]]:
    """Version, schema and rows, read without migrating."""
    with closing(sqlite3.connect(path)) as connection:
        return (
            connection.execute('PRAGMA user_version').fetchone()[0],
            connection.execute('SELECT sql FROM sqlite_master ORDER BY name').fetchall(),
            connection.execute('SELECT * FROM things').fetchall(),
        )


def test_a_new_file_gets_every_step_and_opening_again_changes_nothing(tmp_path: Path):
    path = tmp_path / 'calcify.db'

    _ = _query(path, "INSERT INTO things (name) VALUES ('mop')", [FIRST, SECOND])
    before = path.read_bytes()

    assert _query(path, 'PRAGMA user_version', [FIRST, SECOND]) == [(2,)]
    assert _query(path, 'SELECT name, size FROM things', [FIRST, SECOND]) == [('mop', 1)]
    assert path.read_bytes() == before


def test_an_older_database_is_brought_up_to_date_with_its_rows(tmp_path: Path):
    path = tmp_path / 'calcify.db'
    _ = _query(path, "INSERT INTO things (name) VALUES ('mop')", [FIRST])

    assert _query(path, 'SELECT name, size FROM things', [FIRST, SECOND]) == [('mop', 1)]
    assert _query(path, 'PRAGMA user_version', [FIRST, SECOND]) == [(2,)]


def test_a_step_that_fails_part_way_leaves_nothing_of_itself(tmp_path: Path):
    path = tmp_path / 'calcify.db'
    _ = _query(path, "INSERT INTO things (name) VALUES ('mop')", [FIRST])
    before = _snapshot(path)
    broken: Migration = (*SECOND, "INSERT INTO things (name) VALUES ('broom')", 'CREATE TABLE things (name TEXT)')

    with pytest.raises(sqlite3.OperationalError, match='already exists'):
        _ = open_database(path, [FIRST, broken])

    assert _snapshot(path) == before


def test_a_newer_database_is_refused_and_left_alone(tmp_path: Path):
    path = tmp_path / 'calcify.db'
    _ = _query(path, "INSERT INTO things (name) VALUES ('mop')", [FIRST, SECOND])
    before = path.read_bytes()

    with pytest.raises(NewerDatabaseError, match=r'version 2\b.*version 1\b'):
        _ = open_database(path, [FIRST])

    assert path.read_bytes() == before


def test_threads_opening_one_new_file_apply_each_step_once(tmp_path: Path):
    path = tmp_path / 'calcify.db'
    steps = [FIRST, ("INSERT INTO things (name) VALUES ('mop')",)]
    threads = 8
    barrier = threading.Barrier(threads)

    def open_and_close(_: int):
        _ = barrier.wait(timeout=10)
        open_database(path, steps).close()

    with ThreadPoolExecutor(threads) as pool:
        _ = list(pool.map(open_and_close, range(threads)))

    assert _query(path, 'PRAGMA user_version', steps) == [(2,)]
    assert _query(path, 'SELECT name FROM things', steps) == [('mop',)]


def test_deleting_a_member_row_deletes_its_sessions(tmp_path: Path):
    path = tmp_path / 'calcify.db'
    with closing(Database(path)) as database:
        _ = database.sign_in(Identity('one', 'Dan'))
        kept = database.sign_in(Identity('two', 'Sam')).token

        # Database.remove_member keeps the row, so only SQL deletes one.
        with closing(open_database(path)) as connection:
            _ = connection.execute("DELETE FROM members WHERE sub = 'one'")
            sessions = connection.execute('SELECT member_id FROM sessions').fetchall()

        assert sessions == [('sam',)]
        assert database.member_for_token(kept) is not None
