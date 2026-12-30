# E3.2 Templates in the database: review decisions

Epic `calcify-skx.2`. This file ranks below the
[design](../../design/2026-11-21-caldav-storage.md), the
[phase plan](../../plans/phase-3/README.md) and the
[epic plan](../../plans/phase-3/calcify-skx.2.md).

## Accepted as is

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

## Review-pass rules

- A test that claims to pin a stored or wire format is checked against every
  union member and every key of that format, not only the ones its example
  happens to use. (decided by triage, 2026-12-30)
