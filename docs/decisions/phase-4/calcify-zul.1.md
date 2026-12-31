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

## Deferred

## Rework agreed

- The docstrings of `COUNT_APART` and `Steps.retry` in
  `src/calcify/reactor/steps.py` say that a failed try counts only if its
  complete pass began at least `COUNT_APART` after the last pass that counted
  for that step, and `retry` says that `began` is when the sync pass began.
  The code compares with `>=` and keeps the time for each step, and the
  wording without "at least" and "for that step" read as an exact gap shared
  by all steps. (decided by triage, 2026-12-31)

## Review-pass rules

- A docstring that states a threshold says which side the boundary falls on
  ("at least", "more than") and what the threshold is measured per.
  (decided by triage, 2026-12-31)
