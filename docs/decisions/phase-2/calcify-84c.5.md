# E2.5 List changes: review decisions

Stories of epic `calcify-84c.5`. This file ranks below the design, the
[phase plan](../../plans/phase-2/README.md) and the
[epic plan](../../plans/phase-2/calcify-84c.5.md).

## Accepted as is

## Deferred

## Rework agreed

- The failed-lookup test in `tests/store/test_list_changes.py` is named
  `test_failed_lookup_loses_nothing_the_reads_can_show`, the wording of
  criterion 10 in the epic plan. It checks a `sync` only. No test shows a
  write after a failed lookup, because the test `Proxy` takes no PUT; that
  rests on choice 14 and the reviewer's rule in section 8 of the epic plan.
  (decided by triage, 2026-12-30)

## Review-pass rules

- A test's name claims only what its assertions check. Where the epic plan
  says a behaviour is not tested, no test name covers it.
  (decided by triage, 2026-12-30)
