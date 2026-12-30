# E2.2 Task mutations: review decisions

Stories S1 to S5 of the [epic plan](../../plans/phase-2/calcify-84c.2.md)
(`calcify-84c.2`). This file ranks below the design, the
[phase plan](../../plans/phase-2/README.md) and the epic plan.

## Accepted as is

## Deferred

- Whether an empty summary is allowed is not settled. `POST` and `PATCH` both
  accept `"summary": ""`, and the codec then writes no `SUMMARY` line
  (`text('SUMMARY', task.summary or None)` in `src/calcify/codec/writing.py`),
  so an empty string on `PATCH` removes the line that `null` is refused to
  protect. The model already holds `''` for a task another client stored
  without a `SUMMARY`. The phase plan settles only `null`. A minimum length
  would change what both routes accept and touches `TaskCreate`, which is
  outside S3's files, so it is a follow-up for both routes together and no
  rule is recorded here. (decided by triage, 2026-12-30)

## Rework agreed

- `TaskPatch.summary` is typed `str`, not `str | None`, with a default that is
  never read and is not published. Pydantic refuses `null` itself, the
  published schema says string only, and `TaskPatch` has no validator for it.
  `_edited` in `src/calcify/api/tasks.py` takes the summary by
  `'summary' in named`, as it does every other field. The `TaskPatch`
  docstring claims only that `null` is refused for `summary`.
  (decided by triage, 2026-12-30)
- In `tests/test_api_tasks_caldav.py` the `PATCH` cases on the real store are
  two tests that share one seeding helper: one for the edit the server cannot
  hold (422, object untouched), one for the summary edit (200, the server's
  ETag, the unmodeled line kept). (decided by triage, 2026-12-30)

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
- `tests/test_api_tasks.py` has a test that moves the clock between the first
  refused write of a completion and its reapplied write, through a
  `WatchedStore.meanwhile` entry, and asserts the stored completion time is
  the one the clock gave when the request arrived. It fails if
  `complete_task` reads `context.clock()` inside the callable it hands to
  `TaskWriter.change`. (decided by triage, 2026-12-30)
- The completion-time assertions in `tests/test_api_tasks.py` compare with
  literal times: `datetime(2027, 1, 15, 8, tzinfo=UTC)`, which is where
  `Clock` starts (1_800_000_000), and that plus a `timedelta` for a later
  completion. The test file has no helper that converts the clock's reading
  with the handler's own expression. (decided by triage, 2026-12-30)

## Review-pass rules

- A request body or task that a test on the fake store presents as a success
  is one the real codec also accepts. The fake stores anything, so a body the
  CalDAV store answers with `UnwritableTask` is not used as a success case.
  (decided by triage, 2026-12-30)
- A test of the task routes that needs a store that records, fails or holds
  back writes uses `WatchedStore`, and extends it there if it lacks something.
  It does not subclass `InMemoryTaskStore` in the test file.
  (decided by triage, 2026-12-30)
- A test states the value it expects as a literal, or derives it from a
  literal. It does not compute the expectation with the expression the code
  under test uses. (decided by triage, 2026-12-30)
