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
- Whole days in a `DURATION` are nominal however they are written: `PT24H` adds
  one calendar day and keeps the time of day, the same as `P1D`. `icalendar`
  hands over a `timedelta`, which cannot tell the two apart, and the difference
  only shows for a duration of 24 hours or more, written in hours, that crosses
  a clock change. (decided by triage, 2026-12-29)
- `update` reads the text twice: `icalendar` parses it for the comparison, and
  `lines.scan` finds the line positions. Epic plan section 3 requires editing
  the original lines, and the parsed component keeps no positions. `update`
  takes the presence of `DURATION` and `DUE` and the `STATUS` text from the
  parsed component, not from the scanned lines. (decided by triage, 2026-12-29)
- The codec does not refuse an unpaired surrogate in text. `update` and
  `create` raise `UnicodeEncodeError` for one, not `UnwritableTask`. No such
  string reaches the codec through the API: Pydantic's JSON parsing rejects an
  unpaired surrogate escape. (decided by triage, 2026-12-29)

## Deferred

- A VTODO whose task fields are readable, but which holds one malformed value
  elsewhere, raises `UnreadableTask` and is left out of its list. Cases checked
  with `icalendar` 7.3.3: `PRIORITY:high`, an empty `PRIORITY:`, `GEO:bad`,
  `PERCENT-COMPLETE:x`, an empty `LAST-MODIFIED:`, a `VALARM` with a bad
  `TRIGGER`, and a `VTIMEZONE` without a `TZID` that no property refers to.
  This follows epic plan section 4 ("text `icalendar` can't parse"). Reading
  such a task anyway (a non-numeric `PRIORITY` as 0, and ignoring bad values in
  properties calcify doesn't read) changes what a household member sees, so it
  needs a rule in the epic plan before any code. No sample from a real client
  shows one of these values yet; the samples captured from Reminders
  (`calcify-3xr.2`) are the evidence to decide on. (decided by triage,
  2026-12-29)
- A `VTIMEZONE` that `update` or `create` adds covers 1970 to 2038, the default
  range of `icalendar`'s `Timezone.from_tzinfo`. Checked with 7.3.3 by renaming
  the TZID so that only the component decides the offset: a 2027 time in
  Europe/Berlin reads correctly, and a July 2045 one reads an hour late.
  Calcify resolves an IANA TZID by name, so only a third-party client that
  trusts the component over the name is affected, for times after 2037. The
  epic plan says a `VTIMEZONE` is added, not what range it covers; choosing one
  (a later fixed end, or one that follows the time written) changes stored
  data and needs a rule in the epic plan first. The same work adds a test that
  reads a written `VTIMEZONE` under a TZID that is not an IANA name, because
  the tests only count the components and never check their offsets. (decided
  by triage, 2026-12-29)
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

## Review-pass rules

- A test that decoding does not depend on earlier decodes uses TZIDs that
  resolve as named zones as well as ones that don't: at least a vendor-prefixed
  TZID with and without its leading slash. (decided by triage, 2026-12-29)
- A property the codec reads through a type-specific attribute is tested with
  an explicit `VALUE` parameter as well as the bare form, because `icalendar`
  picks the value class from `VALUE`. In `decode` these are `CATEGORIES`
  (`.cats`) and `DURATION` (`.dt`). (decided by triage, 2026-12-29)
- A test that changes a field through `update` asserts that the saved text
  decodes to the given task, as well as any line it checks. (decided by triage,
  2026-12-29)
- Codec tests load a sample only through `sample()` in `tests/codec/ics.py`,
  which replaces the `{U+2028}` placeholder with the character. No test does
  the replacement itself. (decided by triage, 2026-12-29)
