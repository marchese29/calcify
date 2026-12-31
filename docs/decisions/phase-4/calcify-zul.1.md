# E4.4 JMAP push source: review decisions

Epic `calcify-zul.1`. This file ranks below the
[design](../../design/2026-11-21-caldav-storage.md), the
[phase plan](../../plans/phase-4/README.md) and the
[epic plan](../../plans/phase-4/calcify-zul.1.md).

## Accepted as is

- `src/calcify/reactor/__init__.py` exports `COUNT_APART`, though the epic
  plan's file list for S1 (section 1) does not name that file. The export sits
  beside `MAX_TRIES`, which the reactor tests already import from the package,
  and the tests of the 30-second rule need the constant the same way.
  (decided by triage, 2026-12-31)
- A `State.sync` pass that is cancelled leaves `last_pass_complete` at the
  value it had. The epic plan (sections 2 and 4) names only a pass that was
  incomplete or raised, and only shutdown cancels a pass, after which nothing
  reads the property. A source that cancels a pass while calcify keeps running
  has to settle this first. (decided by triage, 2026-12-31)
- `JmapPush` times silence with `asyncio.timeout(60)`. A stream is closed as
  dead once 60 seconds have passed with no event, which on a real clock is
  always more than 60 seconds of silence, as the epic plan (section 6,
  criterion 4) asks. On the virtual clock, an event due at the very instant
  the timer is due meets it in a tie, and the timer wins: the stream is closed
  and the event is not read. The plan's criteria name no such tie, a real
  clock cannot produce one, and the sync of the next opening covers a lost
  announcement. Reading the event first would take a margin on the timer or a
  task for each event. (decided by triage, 2026-12-31)
- S4 edits `tests/sources/test_polling.py` and adds
  `tests/sources/helpers.py`, though the epic plan's file list for S4
  (section 1) names only new tests in `tests/sources/`. The two source tests
  share their virtual-clock helpers, and the polling test has to import them
  from the new file. (decided by triage, 2026-12-31)
- S5 edits `tests/sources/helpers.py`, though the epic plan's file list for S5
  (section 1) does not name it. The edit only widens the type of the sync that
  `running` accepts, so that `tests/test_app_sources.py` runs its sources with
  the shared helper. (decided by triage, 2026-12-31)

## Deferred

## Rework agreed

- The docstring of `State.last_pass_complete` in
  `src/calcify/state/local_copy.py` says that a cancelled pass leaves the
  value as it was, because the docstring of `sync` names cancellation as a way
  for a pass to end. (decided by triage, 2026-12-31)
- `Syncs` in `tests/sources/test_polling.py` records when a call of it is
  cancelled, and `test_cancelling_ends_it` asserts that the running sync was
  cancelled in the "during a sync" case and that none was in the "while it
  waits" case. A count of starts alone does not show a sync left running after
  the source ended. (decided by triage, 2026-12-31)
- The module docstring of `tests/state/test_sync_finished.py` names
  `State.last_pass_complete` beside `SyncFinished`, and the first case of
  `test_whether_the_last_pass_was_complete_does_not_change_during_one` has the
  id "after the load", since no pass has run before it.
  (decided by triage, 2026-12-31)

- The docstrings of `COUNT_APART` and `Steps.retry` in
  `src/calcify/reactor/steps.py` say that a failed try counts only if its
  complete pass began at least `COUNT_APART` after the last pass that counted
  for that step, and `retry` says that `began` is when the sync pass began.
  The code compares with `>=` and keeps the time for each step, and the
  wording without "at least" and "for that step" read as an exact gap shared
  by all steps. (decided by triage, 2026-12-31)
- In `tests/sources/test_jmap_stream.py`, a redirect of the session resource
  to a second server and a redirect of the event stream to a second server are
  two tests, each with its answers and expected paths written out. They guard
  where the credentials go, and one test that branched on its own parameter
  hid what each case set up. (decided by triage, 2026-12-31)
- In `src/calcify/sources/jmap_stream.py`, the `TimeoutError` of the limit on
  opening is turned into `JmapStreamError` beside the `asyncio.timeout` in
  `open_jmap_stream`, and the `ValidationError` of the session resource beside
  `model_validate_json` in `_open`. `_failures` holds only the HTTP and URL
  errors that opening and reading share, so a message about opening cannot be
  given for a stream that is already open. (decided by triage, 2026-12-31)
- `test_writes_reach_a_subscriber_without_polling` in
  `tests/sources/test_jmap_push_stalwart.py` ends by asserting that calcify
  logged no warning. `JmapPush` syncs on every opening and logs a warning
  before each reconnect, so without the assertion a stream that kept dropping
  would deliver both tasks with no announcement. (decided by triage,
  2026-12-31)
- `tests/sources/helpers.py` holds what the tests of the change sources share
  on the virtual clock: `on_virtual_time`, `now`, the `Syncs` recorder and the
  context manager that runs a source. `test_polling.py` and
  `test_jmap_push.py` import them, and so does any later test that runs a
  source on the virtual clock. (decided by triage, 2026-12-31)
- The fake `Server` in `tests/sources/test_jmap_push.py` records each attempt
  to connect and each close once, in `log`. `attempts` and `closed` are
  read-only properties that read it. (decided by triage, 2026-12-31)
- The docstring of `_DEAD_SECONDS` in `src/calcify/sources/jmap_push.py` says
  that an event arriving at the very instant the time runs out may not be
  read. (decided by triage, 2026-12-31)
- `running` in `tests/sources/helpers.py` accepts any sync callable a
  `ChangeSource` can run, not only a `Syncs` recorder.
  `tests/test_app_sources.py` starts and stops each source that
  `change_sources` builds with it, so how a test stops a source is written
  once. (decided by triage, 2026-12-31)
- `leave_the_lifespan_with_push` in `tests/test_startup.py` enters the
  lifespan with `async with`, as `test_no_task_is_left_after_the_lifespan`
  does, so a wait that times out still closes the store, the database and the
  background tasks. It asserts that leaving took less than
  `STOP_LIMIT_SECONDS`, and an outer timeout fails the test if leaving never
  ends. (decided by triage, 2026-12-31)

## Review-pass rules

- A docstring that states a threshold says which side the boundary falls on
  ("at least", "more than") and what the threshold is measured per.
  (decided by triage, 2026-12-31)
