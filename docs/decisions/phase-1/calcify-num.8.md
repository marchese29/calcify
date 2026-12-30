# E1.8 Startup wiring: decisions

Epic: `calcify-num.8`. This file ranks below the design, the phase plan and
the epic plan.

## Accepted as is

- The lifespan wraps a stop signal only when the handler before it is a
  function. A SIGTERM or SIGINT that is at its default, ignored, or set from
  outside Python is left alone and keeps that effect, and the stopping mark is
  never set for it. The epic plan describes only the uvicorn case, where both
  handlers are functions, and the start command is pinned to uvicorn. Wrapping
  a default handler would mean re-implementing what the default does.
  (decided by triage, 2026-12-29)
- In `tests/test_api_events.py`, the endless steady publisher is written out
  in both `test_a_stream_ends_once_its_session_does` and
  `test_a_stream_ends_once_calcify_is_stopping`. S2 requires the E1.7 tests to
  pass unchanged, so the older test is not edited to share it. A third test
  that needs the steady flow moves it onto the test's `Calcify` class.
  (decided by triage, 2026-12-29)

## Deferred

- `tests/store/stand_in.py` (the CalDAV stand-in and `Proxy`) and
  `tests/store/account.py` (`put_task` and the other account helpers) are
  imported outside the store tests: by `tests/test_startup.py` and by
  `tests/sources/test_polling_caldav.py`. Helpers used by more than one test
  area belong in `tests/support/`, where `process.py` and `caldav_client.py`
  are. The move is its own change, because it edits the imports of
  `tests/store/test_lists.py`, `tests/store/test_sync.py` and
  `tests/sources/test_polling_caldav.py`, none of which the startup story
  changes. It moves both modules together, so that `tests/store/` keeps only
  what the store tests alone use. (decided by triage, 2026-12-29)
- The module docstring of `phase_tests/test_calcify_server.py` says the phase
  test's `xfail` covers a calcify that doesn't start. That marker is gone
  since S1. The docstring is reworded to say what the file tests: that the
  harness reports a calcify that doesn't start as a failed assertion. Neither
  story of this epic may edit that file, so the rewording is a separate change
  to `phase_tests/`. (decided by triage, 2026-12-29)

## Rework agreed

- `tests/test_startup.py` stores its plain test tasks with `put_task` from
  `tests/store/account.py`, as `tests/sources/test_polling_caldav.py` does. It
  defines no VTODO of its own. (decided by triage, 2026-12-29)
- In `tests/test_startup.py`, `failed_start` asks `serves(port, process)`.
  What "calcify is serving" means is written once in that file.
  (decided by triage, 2026-12-29)
- The `lifespan_config` fixture returns `None` and has no `yield`. Its users
  take it through `usefixtures`, and `monkeypatch` does the restoring.
  (decided by triage, 2026-12-29)
- `test_a_stop_during_the_first_sync_abandons_it` shows that nothing was
  served by a refused connection to calcify's port while the sync is held, as
  `test_nothing_is_served_until_the_first_sync_is_done` does. It does not rely
  on the wording of uvicorn's log. (decided by triage, 2026-12-29)
- `_unless_stopped` raises `StoppedError` with a message that doesn't name the
  work it raced: "told to stop before it had started". Only its caller knows
  that the work is the first sync. (decided by triage, 2026-12-29)
- In `tests/test_startup.py`, `STOP_SIGNALS` is defined once, above its first
  use, and `test_it_stops_with_streams_open` is parametrized with it.
  (decided by triage, 2026-12-29)

## Review-pass rules

- A fixture that is only used through `usefixtures` and has no teardown of its
  own returns `None`, without a `yield`. (decided by triage, 2026-12-29)
- A test does not prove that something didn't happen by the absence of a
  third party's log line, unless another test in the file asserts that the
  line appears when it does happen. (decided by triage, 2026-12-29)
