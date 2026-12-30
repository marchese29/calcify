# Phase 1 follow-ups: decisions

Task: `calcify-rmm`. This file ranks below the design, the phase plan, the
epic plans and the files in `docs/decisions/phase-1/`.

## Accepted as is

- `docs/reports/phase-1.md` and the lane table in section 1 of
  `docs/plans/phase-1/calcify-num.3.md` still name `tests/store/` for the
  helpers that moved. The report is a dated account of the phase gate, and the
  lane table says which directories the store stories owned, so both stay as
  written. (decided by triage, 2026-12-29)

## Deferred

## Rework agreed

- A commit that settles a Deferred entry in `docs/decisions/phase-1/` removes
  that entry in the same commit as the code and the plan line. This story
  removes the config loader entry from `calcify-num.3.md`, the member id entry
  from `calcify-num.6.md` and both entries from `calcify-num.8.md`. An empty
  section keeps its heading. (decided by triage, 2026-12-29)
- Every binding record that gives the location of `stand_in.py` or `account.py`
  says `tests/support/`: section 5 of `docs/plans/phase-1/calcify-num.3.md`,
  the `CalDavServerError` rule in `docs/decisions/phase-1/calcify-num.3.md` and
  the `put_task` rule in `docs/decisions/phase-1/calcify-num.8.md`. The move
  was decided with the story, so the path changes ride with it. (decided by
  triage, 2026-12-29)
- Imports from `tests.support` are in alphabetical order by module in every
  file the move touched. (decided by triage, 2026-12-29)

## Review-pass rules

- A Deferred entry in a binding decisions file that describes behavior the
  branch has changed, or work the branch has done, is a blocking finding.
  (decided by triage, 2026-12-29)
