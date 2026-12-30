"""Members, their sessions, templates, and the reactor's checkpoint."""

import hashlib
import itertools
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from calcify.db.identity import Identity, base_member_id, member_name
from calcify.db.schema import open_database, transaction
from calcify.db.template_encoding import decode_template, encode_template
from calcify.model.tasks import Member, MemberId, TemplateId
from calcify.model.templates import Template

SESSION_LIFETIME = timedelta(days=90)
"""Counted from sign-in. Using a session doesn't extend it."""


@dataclass(frozen=True, slots=True)
class SignIn:
    """A new session and whose it is."""

    token: str
    member: Member
    joined: bool
    """This sign-in made them a member: their first, or their first since being removed."""


class NoSuchMember(LookupError):
    """The id names no current member."""


class NoSuchTemplate(LookupError):
    """The id names no template."""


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

    def sign_in(self, identity: Identity) -> SignIn:
        """Starts a session, first making the member if this ``sub`` is new, or bringing them back if removed."""
        token = secrets.token_urlsafe(32)
        with self._lock, transaction(self._connection):
            now = self._clock()
            _ = self._connection.execute('DELETE FROM sessions WHERE expires_at <= ?', (now,))
            row = self._connection.execute(
                'SELECT id, name, removed FROM members WHERE sub = ?', (identity.sub,)
            ).fetchone()
            if row:
                member_id, name, removed = row
                member, joined = Member(member_id, name), bool(removed)
                if joined:
                    _ = self._connection.execute('UPDATE members SET removed = 0 WHERE id = ?', (member.id,))
            else:
                member, joined = self._add_member(identity), True
            _ = self._connection.execute(
                'INSERT INTO sessions (token_hash, member_id, expires_at) VALUES (?, ?, ?)',
                (_hash(token), member.id, now + SESSION_LIFETIME.total_seconds()),
            )
        return SignIn(token, member, joined)

    def _add_member(self, identity: Identity) -> Member:
        """Only inside a transaction, so the id can't be taken between the check and the insert."""
        base = base_member_id(identity)
        member_id = base
        for number in itertools.count(2):
            if not self._connection.execute('SELECT 1 FROM members WHERE id = ?', (member_id,)).fetchone():
                break
            member_id = f'{base}-{number}'
        member = Member(member_id, member_name(identity, member_id))
        _ = self._connection.execute(
            'INSERT INTO members (id, sub, name) VALUES (?, ?, ?)', (member.id, identity.sub, member.name)
        )
        return member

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
        """The current members, ordered by id."""
        with self._lock:
            rows = self._connection.execute('SELECT id, name FROM members WHERE NOT removed ORDER BY id').fetchall()
        return tuple(Member(*row) for row in rows)

    def rename_member(self, member_id: MemberId, name: str) -> Member:
        """Returns the member as renamed. Raises ``NoSuchMember``."""
        with self._lock:
            # Fetching every row finishes the statement, which is what commits it.
            rows = self._connection.execute(
                'UPDATE members SET name = ? WHERE id = ? AND NOT removed RETURNING id, name', (name, member_id)
            ).fetchall()
        if not rows:
            raise NoSuchMember(member_id)
        return Member(*rows[0])

    def remove_member(self, member_id: MemberId) -> Member:
        """Ends all their sessions for good. Returns the member as they were. Raises ``NoSuchMember``."""
        with self._lock, transaction(self._connection):
            rows = self._connection.execute(
                'UPDATE members SET removed = 1 WHERE id = ? AND NOT removed RETURNING id, name', (member_id,)
            ).fetchall()
            if not rows:
                raise NoSuchMember(member_id)
            _ = self._connection.execute('DELETE FROM sessions WHERE member_id = ?', (member_id,))
        return Member(*rows[0])

    def templates(self) -> tuple[Template, ...]:
        """Ordered by id."""
        with self._lock:
            rows = self._connection.execute('SELECT id, definition FROM templates ORDER BY id').fetchall()
        return tuple(decode_template(*row) for row in rows)

    def template(self, template_id: TemplateId) -> Template | None:
        with self._lock:
            row = self._connection.execute(
                'SELECT id, definition FROM templates WHERE id = ?', (template_id,)
            ).fetchone()
        return decode_template(*row) if row else None

    def add_template(self, template: Template):
        """The id must be new."""
        with self._lock:
            _ = self._connection.execute(
                'INSERT INTO templates (id, definition) VALUES (?, ?)', (template.id, encode_template(template))
            )

    def replace_template(self, template: Template):
        """Replaces the one with the same id. Raises ``NoSuchTemplate``."""
        with self._lock:
            replaced = self._connection.execute(
                'UPDATE templates SET definition = ? WHERE id = ?', (encode_template(template), template.id)
            ).rowcount
        if not replaced:
            raise NoSuchTemplate(template.id)

    def remove_template(self, template_id: TemplateId) -> Template:
        """Returns the template as it was, leaving one that can't be read in place. Raises ``NoSuchTemplate``."""
        with self._lock, transaction(self._connection):
            rows = self._connection.execute(
                'DELETE FROM templates WHERE id = ? RETURNING id, definition', (template_id,)
            ).fetchall()
            if not rows:
                raise NoSuchTemplate(template_id)
            return decode_template(*rows[0])

    def load_checkpoint(self) -> datetime | None:
        """In UTC. ``None`` if none was ever saved."""
        with self._lock:
            row = self._connection.execute('SELECT at FROM checkpoint').fetchone()
        return datetime.fromisoformat(row[0]) if row else None

    def save_checkpoint(self, at: datetime):
        """Replaces the saved one, even with an earlier time. ``at`` must have a timezone."""
        with self._lock:
            _ = self._connection.execute(
                'INSERT OR REPLACE INTO checkpoint (id, at) VALUES (1, ?)', (at.astimezone(UTC).isoformat(),)
            )
