# GET /status and the push phase test: review decisions

Task `calcify-0fv`. This file ranks below the
[design](../../design/2026-11-21-caldav-storage.md), the
[phase plan](../../plans/phase-4/README.md) and the
[epic plan](../../plans/phase-4/calcify-zul.1.md).

## Accepted as is

- `SyncCause` has a fourth value, `refused-write`, for the sync that skip asks
  for through `TaskWriter.sync()` after a create was refused. The row for
  `GET /status` in design 7.3 names three causes: a push announcement, the
  push stream opening, and a poll. The bead allows a name for a sync that an
  API call asks for, and skip's is the only one. A client must not treat the
  three causes of the design row as a closed set.
  (decided by triage, 2026-12-31)
- `State.sync` takes its cause with the default `SyncCause.REFUSED_WRITE`.
  Phase plan 1.1 gives the port as `TaskWriter.sync(self) -> None`, for
  bringing the copy up to date after a refused write, and `State` implements
  that port with the same method the change sources call, so a call with no
  cause is the port's call. The change sources cannot leave the cause out:
  `ChangeSource.run` takes a `Callable[[SyncCause], Awaitable[None]]`. A
  caller of `State.sync` that is neither has to give its own cause.
  (decided by triage, 2026-12-31)
- When a stream opening and `state` events wait together, `JmapPush` makes one
  sync of them and gives its cause as `stream-opened`. An opening may stand
  for any change, so it outranks an announcement, and a merged pass never
  counts as proof of push in `test_jmap_push`. `_Waiting` in
  `src/calcify/sources/jmap_push.py` holds the rule.
  (decided by triage, 2026-12-31)
- `_by_announcement` in `phase_tests/test_phase_4.py` waits until `/status`
  counts more passes than before the step's write, and then requires that the
  last pass counted was for an announcement. This is the check of phase plan
  2.2. It attributes the event to the wrong pass only when a second pass ends
  in the same step: a poll beside the delivering announcement fails the step
  and names the poll, and an announcement pass left from the step before can
  pass a step whose event a poll delivered. With polls 300 or 45 seconds
  apart both are rare, and the second still needs a working announcement.
  Telling the passes apart needs `/status` to show more than design 7.3
  gives it, such as whether a pass is running.
  (decided by triage, 2026-12-31)
- `Context.push` defaults to `None`, as `Context.admin` does beside it. What
  guards the wiring is the phase test, which requires `push` in `/status`
  when calcify runs with `jmap_url`. (decided by triage, 2026-12-31)

## Deferred

## Rework agreed

- `test_jmap_push` in `phase_tests/test_phase_4.py` asserts that `/status`
  gives a `push` that is not null. The route tests put a fake in
  `Context.push`, so without the assertion nothing showed that the running
  app hands its push source to the route. (decided by triage, 2026-12-31)
- The docstring of `_by_announcement` in `phase_tests/test_phase_4.py` says
  what is checked: that the last sync pass to have ended, once more have
  ended than when the block began, was for an announcement. A pass is counted
  after its events are sent, so the earlier wording, that the sync ends
  before its events arrive, had the order backwards.
  (decided by triage, 2026-12-31)

## Review-pass rules
