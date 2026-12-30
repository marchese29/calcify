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

- A waiting Update is dropped when its instance moves to another list before
  the retry. `TaskActions._updates` in `src/calcify/reactor/actions.py` binds
  each write to the list the instance was in when the update was asked for, so
  after a move `State.change` raises `NotFound` and the failure rule drops the
  step with a warning. The instance is still open and still of the template,
  and keeps its old fields. It needs a write that fails with `StoreError` and
  a move before the next pass. The design and the plans say nothing about a
  move here, while `Reactor._still_completed` looks in every list so that a
  move does not lose what waits for the triggering instance. Whether an update
  follows a moved instance is settled once, together with E3.7, whose template
  edits reach the same open instances by the same kind of write.
  (decided by triage, 2026-12-30)

## Rework agreed

- `test_an_update_reaches_what_was_created_before_it` in
  `tests/reactor/test_actions.py` puts its two creates in different lists and
  asserts which list holds the renamed instance. With two equal creates it
  showed only that one of the two was renamed, not that it was the earlier
  one, which is what criterion 3 of section 4 of the epic plan says.
  (decided by triage, 2026-12-30)

## Review-pass rules
