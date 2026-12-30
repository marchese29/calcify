# Phase 2 phase test: review decisions

Story P1 of the phase 2 plan (`calcify-84c.9`). This file ranks below the
design and the [phase plan](../../plans/phase-2/README.md).

## Accepted as is

## Deferred

- `phase_tests/test_phase_2.py` and `phase_tests/test_phase_1.py` each write
  their own `calcify.toml` text, and each keep their own `_removed` and their
  own `TypeAdapter(list[object])`. The config blocks differ only in `admin`,
  `exclude_lists` and the poll interval. The shared forms belong in the
  harness: a config writer beside `running_calcify` in
  `phase_tests/calcify_server.py`, and the `task.removed` builder beside
  `Event` in `phase_tests/calcify_client.py`, with both phase tests using
  them. It is left out of P1 because it rewrites the set-up of the passing
  phase 1 test, which P1 does not otherwise touch, and E2.2 waits on P1. It is
  done before a phase 3 test makes a third copy.
  (decided by triage, 2026-12-29)

## Rework agreed

- The phase 2 test parses each snapshot task once, into a model holding `uid`,
  `etag` and `assignee`, all three required. The steps read attributes, not
  dict keys, and nothing narrows a type inside a step.
  (decided by triage, 2026-12-29)
- `_assert_upserted` fails when a named field is absent from the event. Calcify
  sends an unset field as `null`, so `assignee=None` means the key is there and
  null; a missing key is a failure. (decided by triage, 2026-12-29)
- The sort key for members is `json.dumps(value, sort_keys=True)`, as in the
  phase 1 test, so the order does not depend on the key order calcify sends.
  (decided by triage, 2026-12-29)
- Step 3 checks that the `task.upserted` event carries the summary sent and a
  due time that is the same instant as the one sent, whatever offset calcify
  writes it with. The plan chose a timed due date for this step, and nothing
  else in the phase test would notice a create that dropped it.
  (decided by triage, 2026-12-29)

## Review-pass rules

- A phase test reads what calcify sends through a small model of the fields
  its steps use, parsed where the payload arrives. A parse failure is an
  `AssertionError`. Whole payloads compared for equality stay plain JSON
  values. (decided by triage, 2026-12-29)
- A check that a field of an event is `null` requires the key to be present.
  (decided by triage, 2026-12-29)
