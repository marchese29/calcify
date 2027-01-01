# E5.1 Phase contract: review decisions

## Accepted as is

## Deferred

## Rework agreed

- `src/calcify/api/auth.py` has three routers, one for each pair of "needs a
  session" and "sits under `/api`" that its routes use. Each is named for its
  place and carries a one-line docstring giving it: `api_router` (under `/api`,
  needs a session), `logout_router` (needs a session, stays under `/auth`) and
  `sign_in_router` (no session, under `/auth`). The wiring in
  `src/calcify/api/__init__.py` then reads correctly without opening `auth.py`.
  (decided by triage, 2026-12-31)
- Failure messages in tests and phase tests name the path the test calls, with
  its `/api` prefix, so a failing test never points at a path that is a 404.
  (decided by triage, 2026-12-31)
- The model's `DueWindow` refuses a length of more than 36525 days, the limit
  `AfterCompletionSchedule` puts on its interval, for the same reason: a longer
  one could pass the year 9999. The plan and the design give no limit, so the
  window follows the type beside it, and the model refuses the length before
  any template is stored with one.
  (decided by triage, 2026-12-31)
- A test of a type that refuses values also constructs the smallest value it
  accepts, so it fails if the type refuses everything. For `DueWindow` that is
  one day. (decided by triage, 2026-12-31)
- The three `DueRule` bodies of plan section 1.3 (`same_day`, `window` with a
  length, `no_deadline`) are parsed through `SchedulePreviewRequest` in a test,
  because the parallel epics and the web client build on those `kind` values.
  (decided by triage, 2026-12-31)
- The `FULL` task in `tests/test_api_wire.py` sets every field a finished task
  can show, `one_time` included, so the name of the "every field set" test
  holds. (decided by triage, 2026-12-31)

## Review-pass rules
