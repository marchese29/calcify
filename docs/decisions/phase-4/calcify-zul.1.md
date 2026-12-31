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

## Review-pass rules

- A docstring that states a threshold says which side the boundary falls on
  ("at least", "more than") and what the threshold is measured per.
  (decided by triage, 2026-12-31)
