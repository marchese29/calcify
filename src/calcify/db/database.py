"""Members and their sessions."""

import hashlib
import itertools
import secrets
import threading
import time
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

from calcify.db.identity import Identity, base_member_id, member_name
from calcify.db.schema import open_database, transaction
from calcify.model.tasks import Member, MemberId

SESSION_LIFETIME = timedelta(days=90)
"""Counted from sign-in. Using a session doesn't extend it."""


def _hash(token: str) -> bytes:
    """What is stored in place of a session token."""
    return hashlib.sha256(token.encode()).digest()


class Database:
    """Calcify's SQLite database. Every method blocks, and any thread may call it."""

    def __init__(self, path: Path, *, clock: Callable[[], float] = time.time):
        """``clock`` gives the current time in seconds since the epoch."""
        self._connection = open_database(path)
        # One statement or transaction at a time on the shared connection.
        self._lock = threading.Lock()
        self._clock = clock

    def close(self):
        with self._lock:
            self._connection.close()

    def sign_in(self, identity: Identity) -> str:
        """Returns the token of a new session, making the member first if this ``sub`` is new."""
        token = secrets.token_urlsafe(32)
        with self._lock, transaction(self._connection):
            now = self._clock()
            _ = self._connection.execute('DELETE FROM sessions WHERE expires_at <= ?', (now,))
            row = self._connection.execute('SELECT id FROM members WHERE sub = ?', (identity.sub,)).fetchone()
            member_id: MemberId = row[0] if row else self._add_member(identity)
            _ = self._connection.execute(
                'INSERT INTO sessions (token_hash, member_id, expires_at) VALUES (?, ?, ?)',
                (_hash(token), member_id, now + SESSION_LIFETIME.total_seconds()),
            )
        return token

    def _add_member(self, identity: Identity) -> MemberId:
        """Only inside a transaction, so the id can't be taken between the check and the insert."""
        base = base_member_id(identity)
        member_id = base
        for number in itertools.count(2):
            if not self._connection.execute('SELECT 1 FROM members WHERE id = ?', (member_id,)).fetchone():
                break
            member_id = f'{base}-{number}'
        _ = self._connection.execute(
            'INSERT INTO members (id, sub, name) VALUES (?, ?, ?)',
            (member_id, identity.sub, member_name(identity, member_id)),
        )
        return member_id

    def member_for_token(self, token: str) -> Member | None:
        """``None`` for a token that is unknown, ended or expired."""
        with self._lock:
            row = self._connection.execute(
                'SELECT members.id, members.name FROM sessions JOIN members ON members.id = sessions.member_id '
                'WHERE sessions.token_hash = ? AND sessions.expires_at > ?',
                (_hash(token), self._clock()),
            ).fetchone()
        return Member(*row) if row else None

    def end_session(self, token: str):
        """Does nothing for an unknown token."""
        with self._lock:
            _ = self._connection.execute('DELETE FROM sessions WHERE token_hash = ?', (_hash(token),))

    def members(self) -> tuple[Member, ...]:
        with self._lock:
            rows = self._connection.execute('SELECT id, name FROM members ORDER BY id').fetchall()
        return tuple(Member(*row) for row in rows)
