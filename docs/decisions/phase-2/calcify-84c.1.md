# E2.1 Write path: review decisions

Stories S1 to S6 of the [epic plan](../../plans/phase-2/calcify-84c.1.md)
(`calcify-84c.1`). This file ranks below the design, the
[phase plan](../../plans/phase-2/README.md) and the epic plan.

## Accepted as is

## Deferred

## Rework agreed

- `InMemoryTaskStore.sync` reports `removed` in a fixed order: the UIDs the
  token's snapshot held, in the order it held them, then the UIDs created
  through the store since, in the order they were created. The snapshot keeps
  the created UIDs in an insertion-ordered dict, not a set, so the order does
  not depend on the hash seed. The order is a property of the fake only: the
  plan gives `removed` no order and the CalDAV store promises none.
  (decided by triage, 2026-12-29)
- `_Snapshot`'s class docstring says what it is: what a token's holder knows,
  which is the list when the token was issued plus what has been created
  through the store since. The dataclass stays frozen, as no field is
  reassigned. (decided by triage, 2026-12-29)
- The sync-after-create and sync-after-update cases in
  `tests/test_task_store.py` are two tests, not one parametrized test that
  picks its setup by parameter. (decided by triage, 2026-12-29)

## Review-pass rules

- A test in `tests/` that is parametrized does not branch on which parameter
  it received. Cases that need different setup are separate tests.
  (decided by triage, 2026-12-29)
- A test does not assert the order of `DeltaSync.removed` across stores: only
  the fake's order is fixed. (decided by triage, 2026-12-29)
