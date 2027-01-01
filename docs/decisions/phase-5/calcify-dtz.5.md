# Decisions: calcify-dtz.5 (Deadlines and schedules)

## Accepted as is

- `parse_interval` in `src/calcify/model/duration.py` matches the months pattern to choose a parser, and `Months.parse` matches it again. `Months.parse` stands on its own, as the epic plan (2.3) asks, so it refuses a text that is not months whoever calls it; `parse_interval` only chooses between the two parsers. The repeat is one match of a short string. Trying `Months.parse` first and falling back on its `ValueError` would hide the range refusal of `P0M` and `P1201M` behind the other parser's message. (decided by triage, 2027-01-01)
- `_interval` sits beside `_duration` in both `src/calcify/api/schemas.py` and `src/calcify/db/template_encoding.py`, with the same three-way match. Each is six lines that differ in the types accepted and the parser called, and the type checker covers each. A helper that takes the parser and the types would be longer than the two copies it replaces. A third duration-like type in either module is the point to fold them into one. (decided by triage, 2027-01-01)

## Deferred

- `test_the_search_for_points_is_bounded` in `tests/test_pattern.py` proves the bound with `perf_counter() - began < 2`. The assertion is older than S2 (calcify-dtz.5.2), which only moved the test to `FREQ=DAILY;BYMONTH=2;BYMONTHDAY=-30` as its criterion 10 asks. Without the bound the refusal and its message are the same, so nothing `check_pattern` returns or raises tells a bounded search from an unbounded one, and the only other ways to see it from a test are to patch `rrulestr` or to read `_YEARS_AHEAD`, both of which reach into the module. Replacing the clock needs the bound to be something `calcify.model.pattern` shows on its own terms, such as a search that takes its last year as a value; that is a change of the module's shape and is its own task. (decided by triage, 2027-01-01)

## Rework agreed

- A task whose held due time has no day in the household's timezone (such as another client's `DUE` of 0001-01-01T00:00Z read in America/Los_Angeles) is postponed to a day by taking the day given as it is, with no time of day, as before S1 (calcify-dtz.5.1). There is no household clock time to keep, and `_moved_start` in `src/calcify/model/schedules.py` treats the same held date the same way, by falling back to the new due date. `postponed` raises `UnwritableTask` only for the day or time that was asked for, so its message never names a writable day as out of range. The epic plan (2.1, S1 criterion 8) speaks only of a requested day that can't be written. (decided by triage, 2027-01-01)
- `test_a_due_date_that_cannot_be_written_is_refused` in `tests/test_schedules.py` uses `LA` directly. A test parameter exists only when its cases differ in it. (decided by triage, 2027-01-01)
- `_points` in `src/calcify/model/pattern.py` reads as three steps in order: a pattern with `BYSETPOS` returns the library's points as written; the day (and month) a `MONTHLY` or `YEARLY` pattern takes from its first date is written out by its own function; a pattern that names no day above 28 returns the library's points. Only the fall-back is left after those returns. The filter's name says that it also keeps the last day standing in for a named one. Later stories that add to `_points` keep the early returns. (decided by triage, 2027-01-01)
- `check_pattern` parses the pattern text twice, once in `_check_text` and once in `_points`. The parse is a split of a short string, and handing the parts through would make `_check_text` return a value its name does not promise. (decided by triage, 2027-01-01)

## Review-pass rules
