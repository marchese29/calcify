# E1.8 Startup wiring: decisions

Epic: `calcify-num.8`. This file ranks below the design, the phase plan and
the epic plan.

## Accepted as is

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

## Review-pass rules

- A fixture that is only used through `usefixtures` and has no teardown of its
  own returns `None`, without a `yield`. (decided by triage, 2026-12-29)
