# E2.5 List changes: review decisions

Stories of epic `calcify-84c.5`. This file ranks below the design, the
[phase plan](../../plans/phase-2/README.md) and the
[epic plan](../../plans/phase-2/calcify-84c.5.md).

## Accepted as is

## Deferred

- The known limit of choice 2 of the epic plan is tracked by a bead and not
  fixed in this epic: a task list deleted and made again at the same URL
  between two syncs keeps its old tasks on Stalwart. The bead is a P3 bug
  with label `lane:storage`, found from `calcify-84c.5`, and is not a child
  of the phase epic. A fix needs something that tells the two calendars
  apart, which neither test server is known to give.
  (decided by triage, 2026-12-30)

## Rework agreed

- `State` in `src/calcify/state/local_copy.py` keeps one `_ListRecord` per
  list in `_records`: its `TaskList`, its tasks and sync token, and its lock.
  Adding or removing a list is one dict operation, and `_order_lists`
  rebuilds `_records` to keep the order of choice 9. Done by
  `calcify-84c.5.3`; it replaces the three dicts `_lists`, `_held` and
  `_locks`.
  (decided by triage, 2026-12-30)
- In `src/calcify/state/local_copy.py` the list as a whole is `_ListRecord`,
  and its tasks as of a sync token are `_ListTasks`, held in the record's
  `held` field. "Held list" in a docstring means the record.
  (decided by triage, 2026-12-30)
- `State._publish` takes `Sequence[Change]`, not `Iterable[Change]`: it walks
  the changes once per subscriber, which a generator would not survive.
  (decided by triage, 2026-12-30)
- `_warnings` in `tests/state/test_lists.py` stays apart from
  `tests.support.account.warnings` and counts every record of level
  `WARNING`, with no logger filter, as choice 17 of the epic plan defines the
  count on the fake. Its docstring says so. The shared helper, filtered to
  `calcify.`, is for tests on a real server.
  (decided by triage, 2026-12-30)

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
