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

- A Stalwart startup error carries the container's log, read from both of
  `docker logs`' streams, because Stalwart logs to stderr and the container is
  removed straight afterwards. The wait stops as soon as the container is no
  longer running, as Radicale's does when its process exits. A test with a
  stand-in `docker` on `PATH` shows both, so the default suite still runs no
  real Docker command. (decided by triage, 2026-12-29)
- One test runs pytest itself with `--caldav-server=stalwart` and no `docker`
  on `PATH`, on a single fixture-using test, and asserts an error that names
  Docker with nothing passed or skipped. Calling `stalwart_server()` directly
  proves the error but not that the option selects Stalwart, which is what
  S3's criterion 5 protects. (decided by triage, 2026-12-29)
- Each test server has its own module in `tests/support/`: `radicale.py` and
  `stalwart.py`, with what they share in `caldav.py`. `caldav_server.py` holds
  only the `--caldav-server` option and the fixtures, so the choice of server
  is the first thing in it. (decided by triage, 2026-12-29)
- An error from Stalwart's command line tool names the Stalwart command that
  was refused (for example `update Calendar`), not Docker. A `docker run` exit
  status of 125 is Docker's own failure and keeps the Docker heading.
  (decided by triage, 2026-12-29)
- `wait_until_answering` in `tests/support/caldav.py` takes `running` as a
  required argument. Every test server can say whether it is still running,
  and a default of "always running" lets a new server poll a dead process for
  the whole startup timeout without the type checker noticing. (decided by
  triage, 2026-12-29)

## Review-pass rules

- `new_caldav_account` is part of the shared fixture contract. Whatever
  selects the server for `caldav_server` (S3's `--caldav-server` option)
  selects it for `new_caldav_account` too; an account factory that stays on
  Radicale during a Stalwart run is a blocking finding. (decided by triage,
  2026-12-29)
- A status asserted for a request the server refuses on access grounds allows
  both 403 and 404, because the tests run unchanged against Radicale and
  Stalwart and the two need not agree. (decided by triage, 2026-12-29)
