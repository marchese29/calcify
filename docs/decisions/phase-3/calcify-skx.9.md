# E3.10 Chore scenarios end to end: review decisions

Epic `calcify-skx.9`. This file ranks below the
[design](../../design/2026-11-21-caldav-storage.md), the
[phase plan](../../plans/phase-3/README.md) and the
[epic plan](../../plans/phase-3/calcify-skx.9.md).

## Accepted as is

- `add_instance_that_takes_edits`, `EMPTY_EDIT`, `patch_template` and
  `stops_after_a_clean_run` stay in `tests/test_chores.py`, each defined above
  its first caller. A helper moves to `tests/support/` when a second test
  module needs it, which is the rule of S1 in the epic plan (no helper defined
  twice, no test module importing from another). All four have callers in this
  module only. (decided by triage, 2026-12-30)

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
- The predicate that `Outage` in `tests/support/outage.py` takes is named
  `is_try`: a request that shows calcify trying the write. It may match a read,
  as the calendar-multiget REPORT of the template-edit test does, so the name
  does not say "write". The docstring says that the outage begins at the first
  request it matches, and that a test whose polls send the same request calls
  `begin` before it installs `intercept`. (decided by triage, 2026-12-30)

## Review-pass rules

- `tests/test_chores.py` has one idiom for "a later checkpoint is saved":
  `wait_for_checkpoint_after` from `tests/support/calcify_process.py`. A
  hand-written loop over `checkpoint(settings)` that compares times is a
  finding. (decided by triage, 2026-12-30)
