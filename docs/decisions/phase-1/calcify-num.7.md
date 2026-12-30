# E1.7 Event stream: decisions

Epic: `calcify-num.7`. This file ranks below the design, the phase plan and
the epic plan.

## Accepted as is

## Deferred

## Rework agreed

- The fixed -05:00 offset in `tests/test_api_wire.py` is named
  `UTC_MINUS_5`, not after a place. The acceptance criteria fix the offset
  (`2027-01-06T09:00:00-05:00`), not a zone, and in January -05:00 is not
  Chicago time, so a place name invites someone to "correct" the value.
  (decided by triage, 2026-12-29)

## Review-pass rules

- A test constant for a fixed UTC offset is named for the offset. A place
  name is used only for a `ZoneInfo` zone. (decided by triage, 2026-12-29)
