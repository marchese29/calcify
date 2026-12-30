# E3.2 Templates in the database: review decisions

Epic `calcify-skx.2`. This file ranks below the
[design](../../design/2026-11-21-caldav-storage.md), the
[phase plan](../../plans/phase-3/README.md) and the
[epic plan](../../plans/phase-3/calcify-skx.2.md).

## Accepted as is

- `_stream` in `api/events.py` spells out one read block per source (members,
  templates, lists and tasks) and does not share a helper between them. The
  order of the blocks is the members-first rule, and the blocks differ in how
  a change becomes an event: a member change is sent as it is, a template
  change always maps to an event, and a list or task change may map to none.
  A helper would hide the order and need a parameter for each difference.
  (decided by triage, 2026-12-30)
- `_alarm` in `api/template_bodies.py` repeats the one-line wire-to-model
  alarm conversion of `_alarm` in `api/tasks.py`. Sharing it means editing
  `api/tasks.py`, which is not among the files the epic plan lets this epic
  touch, and a one-line conversion of a one-field type does not justify
  widening that list. (decided by triage, 2026-12-30)

## Deferred

## Rework agreed

- The literal-JSON tests in `tests/db/test_templates.py` pin the whole stored
  format: every `kind` of every union (the three schedules, both due rules,
  the three assignee rules, both actions) and every key of an update's
  `changes` appear in a row written by hand in the test. Round-trip tests
  write and read with the same code, so they do not catch a renamed kind or
  key; only a literal row does (epic plan, S1 item 4).
  (decided by triage, 2026-12-30)
- `Database.remove_template` decodes the row inside the transaction that
  deletes it, so a stored row that can't be read raises and stays in the
  database. A failed call changes nothing, as `remove_member` does with its
  check. The epic plan says an unreadable row is an error and is silent on
  removing one. (decided by triage, 2026-12-30)
- `_stream` in `api/events.py` takes the encoded snapshot and the `_Subscribed`
  value whole, and reads the three sets of changes from it. A new source is
  then one field on `_Subscribed`, not one more parameter passed alongside the
  others. The snapshot stays a separate `bytes` argument because it is encoded
  before the response starts, so that a failure is still a 500.
  (decided by triage, 2026-12-30)
- The `run` fixture in `tests/test_api_templates.py` creates its client with
  `trust_env=False`, as every other test client that talks to a served app
  does, so proxy settings in the environment cannot reroute requests to
  127.0.0.1. (decided by triage, 2026-12-30)

## Review-pass rules

- A test that claims to pin a stored or wire format is checked against every
  union member and every key of that format, not only the ones its example
  happens to use. (decided by triage, 2026-12-30)
