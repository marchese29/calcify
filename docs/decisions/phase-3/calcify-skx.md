# Phase 3: review decisions

Epic `calcify-skx`. This file ranks below the design and the
[phase plan](../../plans/phase-3/README.md).

## Accepted as is

- A template edit that changes both the copied fields (title, notes, priority,
  tags, alarm) and the schedule reaches each open instance as one write, so
  each stream gets one `task.upserted` per instance carrying the new fields and
  the new due date. Step 10 of the phase test requires it: after the `PATCH` of
  Water plants it reads exactly two events per stream, the `template.upserted`
  and one `task.upserted` with the new title and the new due date. Phase plan
  1.4 lists the two rewrites as separate bullets and 1.5 calls a step one task
  write; neither says how many writes a combined edit makes. One write per
  instance is the rule, and E3.7 builds to it. (decided by triage, 2026-12-30)

## Deferred

- The shared Stalwart fixture turns off the per-account request limit
  (`rateLimitAuthenticated=null` in `tests/support/stalwart.py`), because the
  phase 3 test polls the server with the account calcify uses. With the limit
  off, no Stalwart test notices a calcify that sends too many requests. Whether
  the limit can stay on is only measurable once the phase 3 test runs past
  step 2, which needs the template routes. When E3.7's last story removes the
  xfail marker, run `uv run pytest phase_tests --caldav-server=stalwart` with
  the limit on, and keep it on if the suite passes.
  (decided by triage, 2026-12-30)

## Rework agreed

- `lines_by_uid` in `tests/support/caldav_client.py` reads a calendar with one
  `calendar-query` REPORT that asks for `calendar-data`, not a PROPFIND and a
  GET per object. The phase 3 test calls it for both lists ten times a second
  while it waits on the server, and step 13 depends on that read being quick.
  (decided by triage, 2026-12-30)
- Steps 6 and 13 of the phase 3 test check that E1 is still on the server with
  an explicit `assert`, not by discarding the result of a URL lookup.
  (decided by triage, 2026-12-30)
- The comment on the Stalwart rate limits says in plain words that a phase
  test polls the server with the same account as calcify, and that together
  they pass the limit per account. (decided by triage, 2026-12-30)

## Review-pass rules

- A check in a phase test is an `assert` with the thing checked in view. A
  call to a helper that asserts inside, with its result discarded, is not a
  check. (decided by triage, 2026-12-30)
