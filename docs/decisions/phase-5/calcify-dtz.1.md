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

## Review-pass rules
