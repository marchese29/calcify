# E4.1 Postpone: review decisions

Epic `calcify-yjc.1`. This file ranks below the
[design](../../design/2026-11-21-caldav-storage.md), the
[phase plan](../../plans/phase-4/README.md) and the
[epic plan](../../plans/phase-4/calcify-yjc.1.md).

## Accepted as is

## Deferred

- `_moved_start` and `_in_utc` in `model/schedules.py` repeat the codec's rule
  for a start beside a due date (`_check` in `codec/writing.py`: same kind,
  start not after due, compared in UTC) and its `at_midnight` helper. The
  model can't import the codec, and the epic plan keeps `calcify.codec` out of
  this epic's files. The round-trip assertion in
  `test_the_start_of_a_postponed_task` fails if the codec becomes stricter;
  nothing fails if it becomes looser. The rule and the midnight helper move
  into `calcify.model`, with the codec importing them, when E4.2 needs the
  same rule for a schedule edit (epic plan, section 5).
  (decided by triage, 2026-12-30)

## Rework agreed

- `test_a_due_date_that_cannot_be_written_is_refused` runs each refused due
  date against a task due on a day and against a task due at a time.
  `_is_same_due` compares two times by subtracting an epoch so that a time
  with no UTC form does not raise `OverflowError` before the `UnwritableTask`
  check, and only a task due at a time reaches that branch.
  (decided by triage, 2026-12-30)
- `_moved_start` names its condition `fits` and returns `due` directly from
  the `except OverflowError` branch, with no `pass` and no nested `if`. Its
  comment says that any date leaving the calendar on the way, the held due
  date included, means the start does not fit.
  (decided by triage, 2026-12-30)

- `test_postponing_an_instance_leaves_its_template` in
  `tests/test_api_tasks.py` gives its template a calendar schedule
  (`FREQ=WEEKLY;BYDAY=TU` from 2027-01-05). With `a_template()`'s default
  `NoSchedule()` there is no schedule to move, so a route that shifted the
  schedule passed the test.
  (decided by triage, 2026-12-30)

## Review-pass rules

- The epoch subtraction in `_is_same_due` is deliberate and is not replaced by
  the codec's `instant` idiom (`astimezone(UTC)`), which raises for a time
  with no UTC form. (decided by triage, 2026-12-30)
