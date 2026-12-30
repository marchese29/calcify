# E3.3 Schedules: review decisions

Epic `calcify-skx.3`. This file ranks below the design, the
[phase plan](../../plans/phase-3/README.md) and the
[epic plan](../../plans/phase-3/calcify-skx.3.md).

## Accepted as is

## Deferred

## Rework agreed

- `tests/test_pattern.py` accepts the limit of every row of the number table
  in `src/calcify/model/pattern.py`, with each sign the row allows, not only
  the `BYDAY` limits the epic plan lists. The limits are Python ranges with an
  exclusive end, so both sides of each range are pinned by a test.
  (decided by triage, 2026-12-30)
- Every number in a pattern (`INTERVAL`, the parts of the number table, and
  the number before a weekday in `BYDAY`) is read by one function in
  `src/calcify/model/pattern.py`. Text that is not a number is refused with a
  message that names the part, never with the message of Python's `int()`.
  Which texts are refused is unchanged. Whether the API shows the message of
  an `InvalidSchedule` is E3.8's to settle. (decided by triage, 2026-12-30)
- `next_due` and `first_due` in `src/calcify/model/schedules.py` raise
  `OverflowError` when the due date can't be expressed before the year 10000,
  and their docstrings say so. That happens for a schedule with a `time` whose
  point is 9999-12-31 and whose time falls in the year 10000 in UTC, and for
  an after-completion interval that passes the year 9999. It is not turned
  into `None`: the epic plan keeps `None` for a pattern with no point left,
  and this point exists. It takes a date at the end of year 9999 set in
  another client. A caller treats the error as it treats the one from
  `offset_due`: a step that can't work. (decided by triage, 2026-12-30)

## Review-pass rules

- A refusal raised in `calcify.model` carries a message written for the value
  at fault. The text of an exception from Python or a library is not passed on
  as the message. (decided by triage, 2026-12-30)
