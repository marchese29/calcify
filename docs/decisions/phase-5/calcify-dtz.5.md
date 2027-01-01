# Decisions: calcify-dtz.5 (Deadlines and schedules)

## Accepted as is

## Deferred

## Rework agreed

- A task whose held due time has no day in the household's timezone (such as another client's `DUE` of 0001-01-01T00:00Z read in America/Los_Angeles) is postponed to a day by taking the day given as it is, with no time of day, as before S1 (calcify-dtz.5.1). There is no household clock time to keep, and `_moved_start` in `src/calcify/model/schedules.py` treats the same held date the same way, by falling back to the new due date. `postponed` raises `UnwritableTask` only for the day or time that was asked for, so its message never names a writable day as out of range. The epic plan (2.1, S1 criterion 8) speaks only of a requested day that can't be written. (decided by triage, 2027-01-01)
- `test_a_due_date_that_cannot_be_written_is_refused` in `tests/test_schedules.py` uses `LA` directly. A test parameter exists only when its cases differ in it. (decided by triage, 2027-01-01)

## Review-pass rules
