# Phase 4 stories directly under the phase epic: review decisions

Epic `calcify-yjc`. This file ranks below the
[design](../../design/2026-11-21-caldav-storage.md) and the
[phase plan](../../plans/phase-4/README.md).

## Accepted as is

## Deferred

## Rework agreed

- `tests/test_caldav_premises.py` has a premise for every announcement that
  `test_jmap_push` rests on, including that Stalwart announces a new task list
  as `Calendar` on the owner's event stream. The phase plan (2.3) names only
  the two task-write premises, but step 4 of the test waits on the `Calendar`
  announcement, and without a premise a server that stops sending it looks
  like a calcify fault. The stream helper in `tests/support/jmap.py` takes the
  types to subscribe to. (decided by triage, 2026-12-30)
- The test support layer has one check that turns a refused response into
  `CalDavServerError`: `checked` in `tests/support/caldav_client.py`, which
  `tests/support/jmap.py` imports. It reads the response before quoting its
  body, so that it also works on a streamed response. A second copy without
  the body made a refused JMAP request report only a status code. (decided by
  triage, 2026-12-30)

## Review-pass rules

- A premise test is owed for each server behavior a phase test waits on, not
  only for those the plan lists by name. (decided by triage, 2026-12-30)
