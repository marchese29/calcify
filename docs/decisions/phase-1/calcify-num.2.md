# E1.2 Codec: review decisions

Epic: `calcify-num.2`. This file ranks below the design, the phase plan and the
[epic plan](../../plans/phase-1/calcify-num.2.md).

## Accepted as is

- `decode` parses with a subclass of `icalendar`'s `ComponentIcalParser` that
  keeps `DUE`, `DTSTART`, `COMPLETED` and the `X-CALCIFY-*` values as written
  and keeps `VTIMEZONE` components out of `icalendar`'s process-wide cache. The
  stock `Component.from_ical` cannot do either: it unescapes an `X-CALCIFY-*`
  value that carries `VALUE=TEXT`, after which the written text can't be
  recovered (epic plan section 5 requires it exactly as written), and it fills
  the cache on every parse. The cost is a dependency on the parser's template
  methods and its `_stack`, bounded by the `<8` pin on `icalendar` and the lock
  file. (decided by triage, 2026-12-29)
- `update` reads the text twice: `icalendar` parses it for the comparison, and
  `lines.scan` finds the line positions. Epic plan section 3 requires editing
  the original lines, and the parsed component keeps no positions. `update`
  takes the presence of `DURATION` and `DUE` and the `STATUS` text from the
  parsed component, not from the scanned lines. (decided by triage, 2026-12-29)
- The codec does not refuse an unpaired surrogate in text. `update` and
  `create` raise `UnicodeEncodeError` for one, not `UnwritableTask`. No such
  string reaches the codec through the API: Pydantic's JSON parsing rejects an
  unpaired surrogate escape. (decided by triage, 2026-12-29)
- `lines.scan` keeps its loop state (the depth, the current component and the
  open `VALARM`) in local variables. Holding the open `VALARM` on `_Todo`
  instead leaves the same depth checks in place, so it reads no more linearly.
  (decided by triage, 2026-12-29)

## Deferred

- A malformed value inside a `VTIMEZONE` raises `UnreadableTask`, even when no
  property refers to that `VTIMEZONE`. Checked with `icalendar` 7.3.3: a
  `VTIMEZONE` with `TZOFFSETTO:junk`, or with an empty `LAST-MODIFIED:`, beside
  a VTODO whose times are all in UTC. Lenient reading (epic plan section 4)
  covers VTODO and `VALARM` only, and the reading table has no row for this
  case. Reading such a task changes what a household member sees, and it needs
  a rule for a broken `VTIMEZONE` that a `DUE` does refer to (refuse the task,
  or read the time in the household timezone as for an unknown `TZID`), so it
  needs a row in epic plan section 4 before any code. The likely shape is
  `ignore_exceptions` on the `VTIMEZONE`, `STANDARD` and `DAYLIGHT` classes in
  calcify's parser, the same way as for VTODO. (decided by triage, 2026-12-29)
- A `VTIMEZONE` that calcify writes lists every clock change from 1970 to the
  year of the task's latest time, with no upper limit. Checked with a
  Europe/Berlin due date in July: year 2200 writes 8 KB, year 3000 writes
  35 KB, and year 9999 writes 268 KB in 0.75 s and still does not cover the
  time, because the range ends at 9999-01-01. Only a placeholder or mistyped
  year gets there. A limit (refusing a year past some bound, or writing such a
  time in UTC without a `VTIMEZONE`) changes what is stored or what an API
  caller is refused, so it needs a rule in epic plan section 5 first. Nothing
  calls `update` or `create` before E2.1 in phase 2, which is where the rule
  is needed by. (decided by triage, 2026-12-29)
- A time with a fraction of a second has no rule. Epic plan section 5 covers
  whole seconds only. `write_time` drops the fraction, then finds that the
  local time doesn't read back as the same instant and writes UTC: a due of
  12:00:00.000005 in Europe/Berlin becomes `DUE:20260701T100000Z`, with no
  TZID. The decoded task never equals the given one, so saving it again
  rewrites `DTSTAMP` and `LAST-MODIFIED`. The choice between truncating in the
  codec, refusing with `UnwritableTask`, and truncating in the caller changes
  what an API caller sees, so it needs a rule in the epic plan. Nothing calls
  `update` or `create` before E2.1 in phase 2, which is where the rule is
  needed by. (decided by triage, 2026-12-29)

## Rework agreed

- No timezone lookup state outlives one `decode`. Named zones resolve through a
  `TZP` created for the lookup, never a module-level one: `TZP.timezone()`
  caches each match under the TZID with its surrounding slashes stripped, so a
  shared instance lets `/example.org/Europe/Berlin` in one object decide how
  `example.org/Europe/Berlin` reads in a later one. (decided by triage,
  2026-12-29)
- The three `X-CALCIFY-*` values are kept as written by the parser, like the
  raw times, so a `VALUE=TEXT` parameter doesn't unescape them (epic plan
  section 5). (decided by triage, 2026-12-29)
- `DUE`, `DTSTART` and `COMPLETED` accept only the iCalendar forms `YYYYMMDD`,
  `YYYYMMDDTHHMMSS` and `YYYYMMDDTHHMMSSZ`. Any other text, including ISO 8601
  forms such as `2026-12-05` and `2026-W50`, raises `UnreadableTask`. (decided
  by triage, 2026-12-29)
- `icalendar` is pinned to `>=7.3.3,<8`. (decided by triage, 2026-12-29)
- `CATEGORIES` is always read as a `vCategory`, whatever `VALUE` parameter the
  line carries: the parser subclass overrides `get_factory_for_property` for
  that name. `icalendar` otherwise picks the class from `VALUE`, so the valid
  line `CATEGORIES;VALUE=TEXT:home,garden` became a `vText` and the task was
  unreadable. (decided by triage, 2026-12-29)
- The rule for which of several VTODOs is the task (epic plan section 4) is
  one function in `reading.py`. `decode` and `lines.scan` both call it, so the
  VTODO that `update` edits is always the one it compared. (decided by triage,
  2026-12-29)
- `reading.read` returns the triggers as a mapping from a `VALARM`'s index
  among the VTODO's `VALARM`s to its `Trigger`, holding only the ones that
  notify at a time. No `None` stands for the others, and `writing.py` needs no
  assert to look up the trigger of a readable alarm. (decided by triage,
  2026-12-29)
- Helpers that more than one codec test module uses live in
  `tests/codec/ics.py`. No test module imports from another test module.
  (decided by triage, 2026-12-29)
- Alarm arithmetic uses `DUE` and `DTSTART` in the zone their line is written
  in, the object's own `VTIMEZONE` included, as epic plan section 6 requires.
  The model `Task` still holds a custom-zone time in the household timezone
  (section 4), so the reading keeps the times as written beside the task, and
  both `Trigger.before_due` and the trigger that `update` writes count days
  from those. The zone is never inferred from the task's converted time.
  (decided by triage, 2026-12-29)
- Whether an alarm is readable, and its `before_due`, is decided in one place
  that turns any out-of-range result into "not readable". A trigger whose time
  or arithmetic leaves the years 1 to 9999, such as
  `TRIGGER;VALUE=DATE-TIME:00010101T000000Z`, makes that `VALARM` unreadable
  and never the task. (decided by triage, 2026-12-29)
- `DURATION` is kept as written by the parser and read as a `CalendarDuration`,
  the same as `TRIGGER`: days are counted on the calendar of the zone `DTSTART`
  is written in, and the time part is elapsed, so `PT24H` is 24 elapsed hours
  and `P1D` keeps the time of day. One implementation,
  `CalendarDuration.after`, does this for both properties. For an all-day
  `DTSTART` the due date is a day: whole days of the duration are added and a
  remainder under a day is dropped. (decided by triage, 2026-12-29)
- A wire `Duration` field states its default as the ISO 8601 string (`"PT0S"`)
  in both the request and the response JSON schema, never as the model
  object's fields. (decided by triage, 2026-12-29)

## Review-pass rules

- A test that decoding does not depend on earlier decodes uses TZIDs that
  resolve as named zones as well as ones that don't: at least a vendor-prefixed
  TZID with and without its leading slash. (decided by triage, 2026-12-29)
- A property is tested with an explicit `VALUE` parameter as well as the bare
  form when `icalendar` would pick its value class from `VALUE`. In `decode`
  these are `CATEGORIES` (read through `.cats`) and `DURATION`
  (`VALUE=DURATION`). (decided by triage, 2026-12-29)
- A test that changes a field through `update` asserts that the saved text
  decodes to the given task, as well as any line it checks. (decided by triage,
  2026-12-29)
- Where the saved text is not meant to decode to the given task (the exception
  in epic plan section 6: a new due date makes a `VALARM` readable), the test
  asserts the task it does decode to. (decided by triage, 2026-12-29)
- Codec tests load a sample only through `sample()` in `tests/codec/ics.py`,
  which replaces the `{U+2028}` placeholder with the character. No test does
  the replacement itself. (decided by triage, 2026-12-29)
- Alarm tests across a clock change cover a `DUE` and a `DTSTART` written in
  the object's own `VTIMEZONE` (a fixed offset that differs from the
  household's), as well as household, UTC and named-zone dates. They check the
  instant a client counting days in that zone fires at, for reading and for a
  rewritten trigger; a round trip through calcify alone cannot show a
  mismatch. (decided by triage, 2026-12-29)
- A wire shape with a default has a test on its validation-mode JSON schema
  when the field's Python type differs from its wire type. (decided by triage,
  2026-12-29)
