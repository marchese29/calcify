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
- Every test in `tests/test_startup.py` that completes a chore on a first start
  waits for `checkpoint(settings) is not None` before it does, as section 5 of
  the epic plan says. This includes
  `test_completing_through_the_api_does_not_wait_for_a_poll` and
  `test_the_due_day_is_a_day_in_the_timezone_of_the_config`. The reactor does
  not hold up serving, so an answer from `/` does not show that it has
  subscribed, and on a first start a completion made before the subscription
  is never followed up. (decided by triage, 2026-12-30)
- `test_completing_a_chore_creates_its_follow_ups_once` reads the checkpoint
  once the one-off is in the snapshot and waits for a different one before it
  compares the UIDs on the server. The snapshot shows that the local copy has
  the change, not that the reactor has handled it. A checkpoint is saved only
  after every change of a complete sync is handled and its writes are awaited,
  so a follow-up wrongly made for the edit or the one-off is on the server by
  then. (decided by triage, 2026-12-30)

## Review-pass rules

- In a test that runs calcify as a process, the signal that the reactor is
  following changes, or has finished handling one, is the saved checkpoint.
  That calcify serves, or that the snapshot holds a task, shows neither.
  (decided by triage, 2026-12-30)
