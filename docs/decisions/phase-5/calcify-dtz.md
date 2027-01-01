# Phase 5 stories directly under the phase epic: review decisions

Epic `calcify-dtz`. This file ranks below the
[design](../../design/2026-11-21-caldav-storage.md) and the
[phase plan](../../plans/phase-5/README.md).

## Accepted as is

## Deferred

## Rework agreed

- Step 3 of `test_hosting` checks the failed sign-in against the contract in
  plan 1.8, not only the looser wording of plan 2.1: the callback's `Location`
  is `/sign-in-failed.html`, and the page there is 200, HTML, not the index
  page, and links to `/auth/login`. Step 1 makes every unknown path outside
  `/api` and `/auth` answer with the index page, so "200 and HTML" alone passes
  for any redirect target, and for a missing `Location` header. (decided by
  triage, 2026-12-31)
- The phase tests have one helper that posts to `/templates/{id}/instances`:
  `make_instance` in `phase_tests/calcify_client.py`, which takes the body and
  the fields the event must carry, and always checks `list_id` and
  `prev_uid=None`. `start_instance` is a thin wrapper over it for a caller that
  names the assignee itself. A second copy in `test_phase_5.py` had dropped the
  `prev_uid` check. (decided by triage, 2026-12-31)

## Review-pass rules

- A phase test step that follows a redirect also shows that the page it lands
  on is not the index page, because the index fallback answers 200 and HTML for
  every unknown path. (decided by triage, 2026-12-31)
