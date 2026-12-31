# E3.10 Chore scenarios end to end: review decisions

Epic `calcify-skx.9`. This file ranks below the
[design](../../design/2026-11-21-caldav-storage.md), the
[phase plan](../../plans/phase-3/README.md) and the
[epic plan](../../plans/phase-3/calcify-skx.9.md).

## Accepted as is

## Deferred

## Rework agreed

- A test that waits for the reactor to have handled what it just did calls
  `wait_for_checkpoint_after(settings)` with no time. It does not read the
  checkpoint, assert that it is not `None` and pass it in: that guard exists
  only for the type checker, and the default also guarantees that the sync
  began after the call. A time is passed only when the wait is for a moment
  read from the server, such as a COMPLETED time. (decided by triage,
  2026-12-30)
- In `test_a_stop_between_the_two_creates_leaves_one_follow_up_of_each`, the
  number of follow-ups of Empty at the moment of the stop is written as a
  number (`1 if stored else 0`), not compared with the `stored` bool. The line
  is the precondition of the scenario, and a failure prints two counts.
  (decided by triage, 2026-12-30)

## Review-pass rules

- `tests/test_chores.py` has one idiom for "a later checkpoint is saved":
  `wait_for_checkpoint_after` from `tests/support/calcify_process.py`. A
  hand-written loop over `checkpoint(settings)` that compares times is a
  finding. (decided by triage, 2026-12-30)
