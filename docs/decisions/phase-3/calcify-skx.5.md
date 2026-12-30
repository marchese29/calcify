# E3.5 Actions: review decisions

Epic `calcify-skx.5`. This file ranks below the
[design](../../design/2026-11-21-caldav-storage.md), the
[phase plan](../../plans/phase-3/README.md) and the
[epic plan](../../plans/phase-3/calcify-skx.5.md).

## Accepted as is

- `RefusingStore.create` in `tests/reactor/test_actions.py` appends `'create'`
  to the inherited `writes` list before it raises a scripted refusal, although
  no test reads `writes` after a refusal. `WatchedStore` documents `writes` as
  the name of every write method called, and its own failing writes are
  recorded there before they raise. Without the line, a refused create is
  missing from `writes`, and a test that asserts `store.writes == []` to show
  that nothing was written passes when a create was made and refused.
  `creates` is a different record: the template of each create, not the name
  of each write. (decided by triage, 2026-12-30)

## Deferred

## Rework agreed

## Review-pass rules
