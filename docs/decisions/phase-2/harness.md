# Phase 2 harness: review decisions

Stories H1 and H2 of the phase 2 plan (`calcify-84c.7`, `calcify-84c.8`). This
file ranks below the design and the
[phase plan](../../plans/phase-2/README.md).

## Accepted as is

- `tests/support/caldav_client._uid` finds an object's UID by reading its
  content lines, not by parsing with `icalendar`. The direct CalDAV helpers are
  the tests' own view of what the server holds, so they do not read it through
  the library calcify reads and writes with: a misreading in that library would
  then be shared by calcify and the test that checks it. The helper also has to
  raise `CalDavServerError` and nothing else, and `object_lines` already gives
  the unfolded lines the plan asks for. The cost is that a `UID` line with
  parameters is not matched; no server or test object writes one.
  (decided by triage, 2026-12-29)

## Deferred

## Rework agreed

- `_uid`'s docstring says that reading lines without `icalendar` is deliberate,
  and why. (decided by triage, 2026-12-29)
- The VTODO line builder lives once, as `vtodo` in
  `tests/support/caldav_client` beside `put_object`. `tests/support/account.py`,
  `tests/test_caldav_premises.py` and `phase_tests/test_phase_1.py` use it from
  there and keep no copy. It has nothing to do with calcify, and the phase 2
  test needs it without importing calcify. (decided by triage, 2026-12-29)

## Review-pass rules

- A helper that builds or reads calendar objects for direct CalDAV use belongs
  in `tests/support/caldav_client`, which never imports calcify, so that
  `phase_tests/` can use it. (decided by triage, 2026-12-29)
