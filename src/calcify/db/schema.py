"""Opening the database file and bringing its schema up to date."""

import sqlite3
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path

type Migration = tuple[str, ...]
"""The SQL statements of one step."""

MIGRATIONS: tuple[Migration, ...] = (
    (
        'CREATE TABLE members (id TEXT PRIMARY KEY NOT NULL, sub TEXT NOT NULL UNIQUE, name TEXT NOT NULL)',
        """
        CREATE TABLE sessions (
            token_hash BLOB PRIMARY KEY NOT NULL,
            member_id TEXT NOT NULL REFERENCES members (id) ON DELETE CASCADE,
            expires_at REAL NOT NULL
        )
        """,
    ),
    # A removed member's row is kept, so their id is never given to someone else.
    ('ALTER TABLE members ADD COLUMN removed INTEGER NOT NULL DEFAULT 0',),
    # Calcify reads a template whole and never queries inside one, so all but the id is one JSON column.
    ('CREATE TABLE templates (id TEXT PRIMARY KEY NOT NULL, definition TEXT NOT NULL)',),
    # One row at most: how far the reactor has got, as ISO 8601 text in UTC, so that no precision is lost.
    ('CREATE TABLE checkpoint (id INTEGER PRIMARY KEY CHECK (id = 1), at TEXT NOT NULL)',),
)
"""Only ever appended to: ``PRAGMA user_version`` counts the steps a database has had."""


class NewerDatabaseError(Exception):
    """The database was written by a later calcify."""

    def __init__(self, found: int, known: int):
        super().__init__(f'the database is at version {found}, but this calcify only knows up to version {known}')


@contextmanager
def transaction(connection: sqlite3.Connection) -> Generator[None]:
    """One write transaction on a connection opened with ``autocommit=True``."""
    _ = connection.execute('BEGIN IMMEDIATE')
    try:
        yield
        _ = connection.execute('COMMIT')
    except BaseException:
        # SQLite has already rolled back after some errors.
        if connection.in_transaction:
            _ = connection.execute('ROLLBACK')
        raise


def open_database(path: Path, migrations: Sequence[Migration] = MIGRATIONS) -> sqlite3.Connection:
    """Creates the file if there is none, and applies the steps it is missing. Any thread may use the connection."""
    connection = sqlite3.connect(path, autocommit=True, check_same_thread=False)
    try:
        _migrate(connection, migrations)
        # Only now: rebuilding a table in a migration must not cascade.
        _ = connection.execute('PRAGMA foreign_keys = ON')
    except BaseException:
        connection.close()
        raise
    return connection


def _migrate(connection: sqlite3.Connection, migrations: Sequence[Migration]):
    version: int = connection.execute('PRAGMA user_version').fetchone()[0]
    if version > len(migrations):
        raise NewerDatabaseError(version, len(migrations))
    for target, statements in enumerate(migrations[version:], start=version + 1):
        with transaction(connection):
            # Another connection may have applied this step while we waited for the lock.
            if connection.execute('PRAGMA user_version').fetchone()[0] >= target:
                continue
            for statement in statements:
                _ = connection.execute(statement)
            _ = connection.execute(f'PRAGMA user_version = {target}')
