# E1.5 CalDAV test server: decisions

Epic: `calcify-num.5`. This file ranks below the design, the phase plan and
the epic plan.

## Accepted as is

- `new_caldav_account` is a public, session-scoped fixture in
  `tests/support/caldav_server.py`, beside `caldav_server`. It returns a
  function that makes a new account on the session's server. The plans name
  only `caldav_server`, but S1's criterion 5 needs two accounts in one test,
  and `caldav_server` is built on the same factory, so there is one way to
  make an account. (decided by triage, 2026-12-29)

## Deferred

## Rework agreed

- `test_accounts_are_separate` shows the owner's calendar listing contains the
  new list before it asserts the other account's listing is empty, and the
  other account requests the owner's list URL and is refused. An "is empty"
  assertion counts only when the same helper is shown finding something in the
  same test file. (decided by triage, 2026-12-29)
- `test_sync_reports_an_add_an_edit_and_a_delete` also syncs with the token of
  a `DeltaSync` that reported changes and asserts that sync is empty. E1.4's
  poll loop relies on each delta's token starting from the state just
  reported, and without this a `sync` that handed back the token it was given
  passes every test. (decided by triage, 2026-12-29)
- `tests/test_task_store.py` has no `typed: TaskStore = store` alias. The
  `_load` and `_delta` helpers take a `TaskStore` and are passed the
  `InMemoryTaskStore`, so basedpyright already proves S2's criterion 1, and a
  second name for the same object suggests a difference that isn't there.
  (decided by triage, 2026-12-29)

## Review-pass rules

- `new_caldav_account` is part of the shared fixture contract. Whatever
  selects the server for `caldav_server` (S3's `--caldav-server` option)
  selects it for `new_caldav_account` too; an account factory that stays on
  Radicale during a Stalwart run is a blocking finding. (decided by triage,
  2026-12-29)
- A status asserted for a request the server refuses on access grounds allows
  both 403 and 404, because the tests run unchanged against Radicale and
  Stalwart and the two need not agree. (decided by triage, 2026-12-29)
