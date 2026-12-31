# E4.2 Skip: review decisions

Epic `calcify-yjc.2`. This file ranks below the
[design](../../design/2026-11-21-caldav-storage.md), the
[phase plan](../../plans/phase-4/README.md) and the
[epic plan](../../plans/phase-4/calcify-yjc.2.md).

## Accepted as is

## Deferred

## Rework agreed

- The docstring of `UnknownId` in `src/calcify/api/template_bodies.py` says
  that a request body or a stored template names the missing id. The skip
  route and the instances route raise it for a list that a stored template's
  action names, with no body involved, and the docstring covered only the
  body. The class stays in `template_bodies.py`: one exception maps to 422 in
  `answering_refusals`, and a move is not worth a second module.
  (decided by triage, 2026-12-31)
- `test_a_skip_runs_no_action_of_the_template` in `tests/test_api_skip.py`
  syncs once, while the reactor runs, and waits for the checkpoint save. It
  has no sync after the reactor is cancelled: a stopped reactor runs no
  action and the assertions read the store, so that sync checked nothing and
  read as the cover for "also after another sync".
  (decided by triage, 2026-12-31)

## Review-pass rules
