# E2.5 List changes: review decisions

Stories of epic `calcify-84c.5`. This file ranks below the design, the
[phase plan](../../plans/phase-2/README.md) and the
[epic plan](../../plans/phase-2/calcify-84c.5.md).

## Accepted as is

## Deferred

- `State` in `src/calcify/state/local_copy.py` keeps what it holds about a
  list in three dicts with one key set: `_lists`, `_held` and `_locks`.
  `_follow_lists` adds to all three in its no-`await` section, and
  `_order_lists` rebuilds `_lists` to keep the order of choice 9. One record
  per list (its `TaskList`, its tasks and token, its lock) would make adding
  or removing a list one dict operation. It is left to S3, which takes a list
  out of all three and so settles the record's shape. S2 only adds, under
  the pass lock, and the reshaping touches every write path in `State`.
  (decided by triage, 2026-12-30)

## Rework agreed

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
