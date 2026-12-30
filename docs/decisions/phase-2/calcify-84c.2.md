# E2.2 Task mutations: review decisions

Stories S1 to S5 of the [epic plan](../../plans/phase-2/calcify-84c.2.md)
(`calcify-84c.2`). This file ranks below the design, the
[phase plan](../../plans/phase-2/README.md) and the epic plan.

## Accepted as is

## Deferred

## Rework agreed

- The "every field set" request body lives once, as `EVERY_FIELD` in
  `tests/support/api.py`, beside `every_field_task`, which gives the model
  `Task` that body stores for a list, UID and ETag. Its `due` and `start` are
  both times, so the real codec accepts it: the codec refuses a task whose due
  is a time and whose start is a day. `tests/test_api_tasks.py` and
  `tests/test_api_tasks_caldav.py` both post that body and compare with that
  task, and keep no copy. (decided by triage, 2026-12-30)
- A route test that needs a store whose write fails uses `WatchedStore` from
  `tests/state/helpers.py` with `write_failure` set, and asserts
  `store.writes` to show the write was reached. `tests/test_api_tasks.py` has
  no store subclass of its own for this. (decided by triage, 2026-12-30)
- `answering_refusals` in `src/calcify/api/refusals.py` has one `except`
  clause per row of the epic plan's table (section 3), and each clause names
  its status code. No exception type is listed twice in the module.
  (decided by triage, 2026-12-30)

## Review-pass rules

- A request body or task that a test on the fake store presents as a success
  is one the real codec also accepts. The fake stores anything, so a body the
  CalDAV store answers with `UnwritableTask` is not used as a success case.
  (decided by triage, 2026-12-30)
- A test of the task routes that needs a store that records, fails or holds
  back writes uses `WatchedStore`, and extends it there if it lacks something.
  It does not subclass `InMemoryTaskStore` in the test file.
  (decided by triage, 2026-12-30)
