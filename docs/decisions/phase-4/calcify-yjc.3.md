# E4.3 History: review decisions

Epic `calcify-yjc.3`. This file ranks below the design, the
[phase plan](../../plans/phase-4/README.md) and the
[epic plan](../../plans/phase-4/calcify-yjc.3.md).

## Accepted as is

## Deferred

## Rework agreed

- The two session tests of the history route in `tests/test_api_history.py`
  each ask for one UID that nobody holds, as the session tests of the other
  task routes do. They are not parametrized over a "held" and an "unknown"
  UID: neither test stores a task, so the two cases were the same case. A 401
  for a task that is not held is what the epic plan's criterion 13 asks for.
  (decided by triage, 2026-12-30)

## Review-pass rules

- A test parameter names a difference the test really sets up. Two cases that
  run the same path are one case. (decided by triage, 2026-12-30)
