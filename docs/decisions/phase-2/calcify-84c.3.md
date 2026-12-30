# E2.3 Member admin routes: review decisions

Stories of epic `calcify-84c.3`. This file ranks below the design, the
[phase plan](../../plans/phase-2/README.md) and the
[epic plan](../../plans/phase-2/calcify-84c.3.md).

## Accepted as is

## Deferred

## Rework agreed

- The schema test that deletes a `members` row with SQL and checks the
  `ON DELETE CASCADE` on `sessions` is named
  `test_deleting_a_member_row_deletes_its_sessions`. "Removing a member" means
  `Database.remove_member`, which keeps the row and deletes the sessions
  itself; that operation is tested in `tests/db/test_database.py`.
  (decided by triage, 2026-12-29)

## Review-pass rules

- In test names and comments, "remove" a member means
  `Database.remove_member` (the row stays, marked removed). Deleting a
  `members` row is called "delete". (decided by triage, 2026-12-29)
