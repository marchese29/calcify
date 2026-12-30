# E1.7 Event stream: decisions

Epic: `calcify-num.7`. This file ranks below the design, the phase plan and
the epic plan.

## Accepted as is

- When the keep-alive's session check itself raises (for example a SQLite
  error) on an open stream, the exception leaves the stream and the response
  is cut off, not ended normally. This fails closed: no event is sent on a
  session that could not be confirmed, the server logs the error, and the
  client reconnects and meets the ordinary 401 or 500 before the first byte.
  The stream does not catch the error to end cleanly, because that would hide
  a database failure as a normal end. (decided by triage, 2026-12-29)

## Deferred

## Rework agreed

- The stream reader in `tests/support/event_stream.py` returns a frozen
  `Event(name, data)` dataclass, the shape the phase decisions set for an
  event read from the stream. Tests read `event.name` and `event.data`, and
  never index an event by position. (decided by triage, 2026-12-29)
- `_subscribed` in `api/events.py` declares `SignedInMember` itself. The plan
  fixes the order as session check, members, subscription, and the dependency
  that subscribes states the first step where it happens, not only through the
  router in `api/__init__.py`. FastAPI caches a dependency per request, so the
  session is still read once. (decided by triage, 2026-12-29)
- The result of `_subscribed` reaches the handler through a named alias,
  `Subscribed`, as `SessionToken` and `SignedInMember` do. The tuple type is
  written once. (decided by triage, 2026-12-29)
- The `dead_token` fixture (made-up, expired, ended) lives in
  `tests/conftest.py` and serves both `test_api_session.py` and
  `test_api_events.py`. There is one definition of a dead session in the
  tests. (decided by triage, 2026-12-29)

- The fixed -05:00 offset in `tests/test_api_wire.py` is named
  `UTC_MINUS_5`, not after a place. The acceptance criteria fix the offset
  (`2027-01-06T09:00:00-05:00`), not a zone, and in January -05:00 is not
  Chicago time, so a place name invites someone to "correct" the value.
  (decided by triage, 2026-12-29)

## Review-pass rules

- A test constant for a fixed UTC offset is named for the offset. A place
  name is used only for a `ZoneInfo` zone. (decided by triage, 2026-12-29)
- A dependency that must run after the session check declares
  `SignedInMember` (or `SessionToken`) in its own signature. Relying only on
  a router-level dependency in another file for that order is a finding.
  (decided by triage, 2026-12-29)
