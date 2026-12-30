# Phase 2 follow-ups: review decisions

Bead `calcify-3my`: refuse empty summaries, share the phase test helpers, one
bounded change queue. This file ranks below the design and the
[phase plan](../../plans/phase-2/README.md).

## Accepted as is

- A task summary that is empty or only whitespace is refused with 422 on
  `POST /lists/{list}/tasks` and `PATCH /lists/{list}/tasks/{uid}`. The rule
  is one type, `Summary` in `src/calcify/api/schemas.py`, used by
  `TaskCreate.summary` and `TaskPatch.summary`. Reading stays lenient: a task
  another client stored without a `SUMMARY` is read with `''`, shown on the
  stream, edited by a `PATCH` that does not name `summary`, and given a title
  by one that does. Dan decided this on 2026-12-30 (bead `calcify-vvq`). The
  phase plan settles only `"summary": null`; this settles the empty string,
  and it settles the "Deferred" entry on empty summaries in
  [calcify-84c.2.md](calcify-84c.2.md), which no longer describes the code.
  (decided by triage, 2026-12-30)

## Deferred

- `TemplateCreate.summary` is a plain `str` and `TemplatePatch.summary` is
  `str | None`, so a template title can be blank. A template's title becomes
  the title of its instances (design 5.1), so once phase 3 implements the
  template routes a blank title would let calcify create tasks with no
  `SUMMARY`, which the `Summary` type prevents for the task routes. The
  decision of 2026-12-30 names only the two task routes and the template
  routes are stubs, so the template schemas are unchanged here. The phase 3
  contract decides whether template titles use `Summary`.
  (decided by triage, 2026-12-30)

## Rework agreed

- `tests/test_subscriber.py` pins both sides of the limit of `Changes` on the
  class itself: one more change than the limit waiting ends the reader (one
  change for a limit of 0, three for a limit of 2), and exactly the limit
  waiting (two for a limit of 2) are both read, in order.
  (decided by triage, 2026-12-30)

## Review-pass rules

- A test of a limit puts exactly one more than the limit for the refused side
  and exactly the limit for the allowed side. A count well past the limit does
  not show where the boundary is. (decided by triage, 2026-12-30)
