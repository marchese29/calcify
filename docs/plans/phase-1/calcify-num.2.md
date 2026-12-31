# E1.2 Codec: epic plan

Epic: `calcify-num.2` (lane Storage). Date: 2026-12-29.

`calcify.codec` turns the iCalendar text of one CalDAV object into a model
`Task`, and writes a `Task` back into that text without disturbing anything
calcify doesn't understand. It does no I/O and is the only module that knows
the iCalendar format [8]. Numbers in brackets are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
and the [phase plan](README.md).

## 1. Stories

Three stories, stacked in this order.

| Key | Story | Track | Stacked on |
| --- | --- | --- | --- |
| S1 | Read a VTODO as a task | full | main |
| S2 | Write a task back without disturbing other data | full | S1 |
| S3 | Read and write alarms | full | S2 |

**Files.** `src/calcify/codec/`, `tests/codec/` (tests and `.ics` samples), and
in S1 only `pyproject.toml` and `uv.lock` for the `icalendar` dependency. The
Ops lane may change those two at the same time. On a conflict, keep both
dependency entries and regenerate the lock with `uv lock`; never merge
`uv.lock` by hand.

## 2. Interface

`calcify.codec` exports exactly these. E1.3 uses `decode` in this phase; E2.1
uses the other two in phase 2.

```python
def decode(ics: str, *, list_id: ListId, etag: ETag, timezone: ZoneInfo) -> Task: ...
def update(ics: str, task: Task, *, now: datetime, timezone: ZoneInfo) -> str: ...
def create(task: Task, *, now: datetime, timezone: ZoneInfo) -> str: ...


class UnreadableTask(ValueError): ...  # from decode, and from update when ics can't be read


class UnwritableTask(ValueError): ...  # from update and create
```

- `timezone` is the household timezone from the config.
- `now` is passed in, so output is predictable in tests.
- `update` and `create` ignore `task.list_id` and `task.etag`, which aren't
  part of the VTODO.

## 3. Approach

**Reading** parses with `icalendar` 7.

**Writing back** edits the original text. It does not re-serialize the parsed
component. `update` decodes the original, compares each field with the given
task, and replaces only the content lines of the fields that differ, plus the
few lines that are read together with them (section 5). Every other line stays
as it was, in place, folds included.

The reason is a check run for this plan with `icalendar` 7.3.3 on Python 3.15.
Parsing and re-serializing an object, even with `sorted=False`:

- turns `X-FOO;VALUE=TEXT:one\,two,three` into `one\,two\,three`, which changes
  another client's data
- moves repeated properties together, refolds lines and uppercases names

Design section 9 says the raw `icalendar` component is how calcify reads and
writes custom properties. That holds for reading, and `icalendar` still
serializes the new lines. Copying the lines calcify doesn't touch is what
tenet 2 and the breakdown's "byte for byte" require.

Comparing fields also gives the right result where reading loses detail. A task
read from `STATUS:IN-PROCESS` is open; saving it with a new title leaves
`IN-PROCESS` alone.

## 4. Rules for reading

Contract rules in the phase plan (1.1) apply and aren't repeated.

| Case | Result |
| --- | --- |
| No VTODO, no `UID` or an empty one, or text `icalendar` can't parse | `UnreadableTask`. The store logs it and leaves the object out |
| A malformed value in a VTODO or `VALARM` property calcify doesn't read | Ignored. The line is kept as written |
| A malformed `PRIORITY` | 0 |
| A malformed `DUE`, `DTSTART` or `COMPLETED`, or a `DURATION` the due date would come from | `UnreadableTask`: showing the task without the date would misstate when it is due or done |
| A malformed `TRIGGER` | That `VALARM` is not readable (section 6) |
| A line in a VTODO or `VALARM` that `icalendar` can't split into name and value | Skipped, and kept as written |
| A `VTIMEZONE` without a `TZID` | Ignored |
| A malformed value in a `VTIMEZONE` or its `STANDARD` or `DAYLIGHT` parts, such as `TZOFFSETTO:junk` or an empty `LAST-MODIFIED` | The task is read, whether or not a time refers to that `VTIMEZONE`. If the `VTIMEZONE` still gives an offset for a time that refers to it, it is used as usual. If it doesn't, the time resolves as if the object had no `VTIMEZONE` for that `TZID` (steps 1 and 3 below). The lines are kept as written |
| Several VTODOs with one UID | The one without `RECURRENCE-ID`. If all have one, the first |
| A single-value property appears twice | The first |
| No `SUMMARY` | `''` |
| `PRIORITY` outside 0 to 9 | 0. The wire `Task` would reject it and break the snapshot |
| Several `CATEGORIES` lines | All values, in order; empty values dropped |
| Empty `X-CALCIFY-*` value | `None` |
| Unknown `STATUS` value | As if `STATUS` were missing |
| `COMPLETED` on a task whose `STATUS` isn't `COMPLETED` | `STATUS` decides the status; `completed` still holds the time |
| `COMPLETED` given as a day | Midnight that day in the household timezone |
| `DTSTART` and `DURATION`, no `DUE` | Due is start plus the duration as a calendar duration: days are counted on the calendar of the zone `DTSTART` is in and the time part is elapsed, so `PT24H` is 24 elapsed hours. For an all-day `DTSTART` the due date is a day, with whole days added |
| `RRULE` | Ignored, and kept in the text |

**Timezones.** Every datetime in a decoded `Task` carries a `ZoneInfo`. A
`TZID` resolves in this order:

1. An IANA name, plain or with a vendor prefix, or a Windows zone name: that
   zone
2. The object's own `VTIMEZONE`: the same instant, expressed in the household
   timezone
3. Otherwise there is no usable timezone, so the time is read in the household
   timezone

If a Windows name comes with its own `VTIMEZONE`, either 1 or 2 is acceptable.

**Malformed values** are tolerated by `icalendar`'s own error-tolerant mode
(`Component.ignore_exceptions`), turned on for VTODO, `VALARM`, `VTIMEZONE`,
`STANDARD` and `DAYLIGHT` in calcify's parser only, not on the library's
classes.

`icalendar` caches custom timezones by `TZID` for the whole process. In the
check, a second object with the same `TZID` but a different `VTIMEZONE` got the
first object's offset, and so did an object with no `VTIMEZONE`. Decoding must
not depend on what was decoded before; S1 has a criterion for this.

## 5. Rules for writing

- **Law.** `decode(update(ics, task))` equals `task`, for any task the codec
  accepts whose text uses `\n` line breaks. Two times are equal when they are
  the same instant. The exceptions are about alarms (section 6): one that could
  not be read before, and one on a due date written outside the household
  timezone.
- **Whole seconds.** A time with a fraction of a second is refused. Fractions
  are dropped where a time enters calcify (the API request schemas truncate),
  so the codec never sees one from a correct caller.
- **Fields that are read together.** Some fields are decoded from more than one
  property, so replacing only the differing field's lines can change another
  field. Two rules cover this, and section 6 has the ones for alarms:
  - *`DURATION`.* When `due` or `start` changes on an object that has
    `DURATION`, `DURATION` is removed, and `DUE` is written if the task has a
    due date that no `DUE` line holds yet. This covers changing or clearing
    either field, and avoids `DUE` beside `DURATION`, which iCalendar forbids.
  - *`STATUS` and `COMPLETED`.* When `status` or `completed` changes, `STATUS` is
    also written if the lines left in place would otherwise read as a different
    status. This matters when `STATUS` is missing or unknown.
- **Nothing changed.** `update` returns the original lines and touches no
  timestamp.
- **Something changed.** `DTSTAMP` and `LAST-MODIFIED` become `now` in UTC.
  `SEQUENCE` is left alone.
- **Same instant is no change.** Two datetimes for the same instant in
  different zones are equal, so the line is not rewritten. Every comparison and
  subtraction of times converts to UTC first. Plain `==` is wrong around the end
  of daylight saving: checked in Python 3.15, the two passes through a repeated
  hour compare equal in one zone, and a time in that hour never equals its own
  UTC form.
- **Line endings.** Output always uses CRLF, as iCalendar requires. A CalDAV
  REPORT delivers text with LF only, so the original endings aren't available.
  "Unchanged" means unchanged apart from this. Lines split at CRLF and LF only,
  not at other characters Python's `splitlines` treats as breaks.
- **Scope.** Only the VTODO that `decode` reads is edited.
- **Clearing a field** removes its lines. Changing a field that has several
  lines leaves one. A line for a property the VTODO lacked goes before its first
  subcomponent.
- **Days** are written as `VALUE=DATE`.
- **Times** in a named zone are written with its `TZID`, and a `VTIMEZONE` is
  added if the object lacks one. UTC times are written with `Z`. A fixed
  offset, which is what the API receives, has no name to write, so it is
  converted to the household timezone first. If the local time with its `TZID`
  would not read back as the same instant, the time is written in UTC instead.
  That happens in the second pass through the hour repeated when daylight
  saving ends, in a named zone as well as the household one.
- **`VTIMEZONE` range.** One that calcify writes covers 1970 to 2038, widened
  to take in the years of the task's times in that zone, up to 2100. One
  already in the object is kept if it puts each time being written at the
  right instant, and is replaced otherwise. Calcify never writes one that
  covers a year after 2100: a later `due` or `start` is refused (below), since
  one for the year 9999 is 268 KB and still does not cover the time.
- **`COMPLETED`** is always written in UTC.
- **`X-CALCIFY-*` values** are read and written exactly as they are, with no
  escaping.
- **Refused with `UnwritableTask`.** A value that can't be written validly, or
  would not read back, is refused rather than quietly altered. The checks apply
  only to fields that changed, so an object another client left in such a state
  can still have its other fields edited. `create` checks every field.
  - an `X-CALCIFY-*` value that is empty, or has a comma, semicolon, line break
    or other control character [4.3]. `None` is how a caller clears one
  - a control character other than tab or a line break in `summary`,
    `description` or a category. iCalendar text can't hold them (U+0000 to
    U+001F and U+007F)
  - an empty category
  - a priority outside 0 to 9
  - a `uid` that differs from the object's, or for `create` one that is empty or
    has a control character
  - when `due` or `start` changes: one a day and the other a time, or a due
    before the start
  - a `due`, `start` or `completed` with a fraction of a second
  - when `due` or `start` changes: one in a year after 2100, whether a day or a
    time. An object another client gave such a date can still be read, and its
    other fields edited
- **`create`** writes a `VCALENDAR` with `VERSION`, `PRODID` and one VTODO,
  following the same rules. It always writes `STATUS`.

## 6. Rules for alarms

A task has at most one alarm in the model, but a VTODO can hold several.

**Reading.** `alarm` is the first readable `VALARM`. One is readable when all of
these hold:

- its `ACTION` is `DISPLAY` or `AUDIO`
- its `TRIGGER` is well formed
- it isn't a location alarm (`PROXIMITY` or `X-APPLE-PROXIMITY`). Those carry a
  placeholder trigger in 1976 that would read as an alarm 50 years early
- the task has a due date and the trigger falls at or before it

**Calendar durations.** `before_due` is a `CalendarDuration`: whole calendar
days, held apart from exact hours, minutes and seconds. `P1D` before a due time
is the same clock time the day before in the household timezone, 23 or 25 hours
across a clock change. `PT24H` in a `TRIGGER` is 24 elapsed hours.

A trigger fires when a client that counts days nominally, as iCalendar defines
them, would fire it: the days are counted on the calendar of the zone that the
`DUE` (with `RELATED=END`) or `DTSTART` (otherwise) is in, then the time part is
added as elapsed time.

| Trigger | `before_due` |
| --- | --- |
| Duration with `RELATED=END`, due date in the household timezone or all day | The duration, negated, as written |
| Any other duration with `RELATED=END` | From when it fires to the due date |
| Duration related to the start (the default) | From when it fires to the due date. Not readable without `DTSTART` |
| Absolute time | From that time to the due date |

"From a time to the due date" is the most whole days that fit, counted back
from the due date on the household's calendar, then the rest as elapsed time.
For an all-day date, the moment used is midnight in the household timezone.

**Writing.**

- A changed alarm rewrites the `TRIGGER` of the alarm that was read, as a
  duration with `RELATED=END`, and leaves that `VALARM`'s other lines alone.
- The duration written is `before_due`, negated, if a client counting it from
  the `DUE` line fires when calcify does. Otherwise, as for a `DUE` in UTC when
  the days span a household clock change, it is written as elapsed time only
  (`-PT25H`). Such an alarm reads back by the "from a time to the due date"
  rule, so one given as `PT24H` reads back as `P1D`.
- When `due` or `start` moves and the task's alarm stays, the trigger is
  rewritten only if it would no longer mean the same `before_due`. An absolute
  trigger needs this. One with `RELATED=END` needs it only when the due date
  moves to or from a zone that counts its days differently.
- A new alarm is appended as a `DISPLAY` alarm with a `DESCRIPTION`.
- Clearing the alarm removes every readable `VALARM`; otherwise the next one
  would take its place.
- A `VALARM` that wasn't readable is never touched. If a new due date makes one
  readable, the next decode reports it. That is the exception to the law.
- Refused with `UnwritableTask`:
  - an alarm on a task with no due date, including when `due` is cleared and the
    alarm is kept
  - a negative `before_due`, which is an alarm after the due date. It would be
    written but read back as no alarm, so calcify could neither show nor clear
    it while phones still fired it

## 7. Samples

The samples captured from Reminders come from phase 0 (E0.2, `calcify-3xr.2`),
which hasn't started. The stories use hand-written samples, including ones that
imitate Reminders. The phase plan asks E1.2 to file a bead for adding the
captured ones. That bead is **not filed yet**: whoever loads this plan's stories
files it, blocked by `calcify-3xr.2`.

Samples are stored with LF endings, and the tests convert them to CRLF where it
matters.

## 8. Notes for later epics

- **E1.3** should pass `decode` the server's text from python-caldav's
  `raw_data`, not `data`. `data` runs fixups that rewrite the object, and in
  phase 2 those edits would be written back.
- **E2.1** needs the object's original text for `update`. The model `Task`
  doesn't carry it, so the store has to keep it or fetch it again.
- **E2.1** decides whether completing a task also sets `PERCENT-COMPLETE`. The
  codec preserves that property and does nothing else with it.
- **E2.1** turns `UnwritableTask` into a client error. The wire shapes accept
  some values the codec refuses: a negative `before_due`, empty categories or
  assignee, and control characters. Clearing the due date of a task with an
  alarm must clear the alarm too.
- **E0.2** should check that Reminders honors a trigger with `RELATED=END`. If
  it doesn't, only the writing half of section 6 changes.

## 9. Acceptance criteria

"Unchanged" means identical apart from line endings, which are always CRLF in
the output, for LF and CRLF input alike. Times are compared as instants.

### S1. Read a VTODO as a task

1. A sample with every native field except an alarm, plus all three
   `X-CALCIFY-*` properties, decodes to exactly the expected `Task`, including
   the `list_id` and `etag` passed in. One with only `UID` and `SUMMARY` decodes
   with every other field at its default.
2. All-day `DUE` and `DTSTART` decode to `date`, not `datetime`, with or without
   `VALUE=DATE`.
3. Timed values decode to aware datetimes whose `tzinfo` is a `ZoneInfo`, for
   UTC, an IANA `TZID`, a vendor-prefixed one, a Windows name without a
   `VTIMEZONE`, and a custom `TZID` defined by the object's own `VTIMEZONE`
   (same instant, in the household timezone). A floating time, and an unknown
   `TZID` without a `VTIMEZONE`, are read in the household timezone.
4. In one process, two objects with the same custom `TZID` but different
   `VTIMEZONE` offsets each decode with their own offset, and an object with
   that `TZID` and no `VTIMEZONE` is read in the household timezone, in any
   decode order.
5. `STATUS` missing is open; missing with `COMPLETED` is completed;
   `IN-PROCESS` is open; an unknown value reads as if missing; `COMPLETED` and
   `CANCELLED` map to their statuses. `NEEDS-ACTION` with a `COMPLETED` time is
   open and keeps the time.
6. `COMPLETED` given as a day decodes to midnight in the household timezone.
7. `PRIORITY` outside 0 to 9 decodes to 0. Several `CATEGORIES` lines combine in
   order, escaped commas unescaped and empty values dropped. A missing
   `SUMMARY` decodes to `''`, an empty `X-CALCIFY-*` value to `None`. The first
   of a repeated single-value property wins.
8. `DTSTART` plus `DURATION` without `DUE` gives due = start + duration.
9. With several VTODOs sharing a UID, the one without `RECURRENCE-ID` is read
   even when it isn't first. An `RRULE` doesn't prevent decoding.
10. Empty text, text that isn't iCalendar, an object without a VTODO, a VTODO
    with a missing or empty `UID`, and one with an unparseable `DUE` each raise
    `UnreadableTask` and no other exception type.

### S2. Write a task back without disturbing other data

1. Updating with the task as decoded returns every line unchanged, `DTSTAMP` and
   `LAST-MODIFIED` included, for every readable sample.
2. Changing the title leaves every line except `SUMMARY`, `DTSTAMP` and
   `LAST-MODIFIED` unchanged and in order. The sample includes
   `X-FOO;VALUE=TEXT:one\,two,three`; the same X- property twice with another
   between; a lowercase property name; a folded line; a property containing
   U+2028; `RRULE`; `ATTACH`; a `VALARM`; a `VTIMEZONE`; and a second VTODO with
   `RECURRENCE-ID`.
3. When something changes, `DTSTAMP` and `LAST-MODIFIED` equal `now` in UTC and
   `SEQUENCE` is unchanged.
4. For each field except the alarm, setting, changing and clearing it (where the
   model allows) decodes to the given task. This covers text with commas,
   semicolons, backslashes, tabs, newlines, and non-ASCII characters long enough
   to fold. `\r\n`, `\n` and `\r` in text never start a new content line.
5. On a `DTSTART` plus `DURATION` sample without `DUE`, each of these decodes to
   the given task and leaves no `DURATION`: changing only `start`, clearing only
   `start`, changing only `due`, clearing only `due`. The first three leave one
   `DUE` line, the last none. Changing only the title keeps `DURATION`.
6. On a sample without `STATUS`: with `COMPLETED` present, clearing `completed`
   while the status stays completed decodes as completed; without `COMPLETED`,
   setting `completed` while the status stays open decodes as open. Both also
   hold for a sample with an unknown `STATUS` value.
7. Changing the title of a `STATUS:IN-PROCESS` task keeps that line. Passing
   `due` as the same instant in another timezone or as a fixed offset leaves the
   `DUE` line unchanged, including for a time in the hour repeated when daylight
   saving ends.
8. Days are written with `VALUE=DATE`. A time in a named zone is written with
   its `TZID`, and the object then has exactly one `VTIMEZONE` for it, whether
   or not it had one before. UTC is written with `Z`. A fixed-offset time is
   written in the household timezone at the same instant. `COMPLETED` is always
   in UTC.
9. For the hour repeated when daylight saving ends, a `due` in the first pass is
   written with a `TZID` and one in the second pass in UTC, for both a
   fixed-offset time and a named zone with `fold=1`. All decode to the instant
   given. Changing `due` from one pass to the other counts as a change.
10. Changing a field with several `CATEGORIES` lines leaves one. A property the
    VTODO lacked is added before its first `VALARM`.
11. `update` (when that field changes) and `create` raise `UnwritableTask` for:
    an `X-CALCIFY-*` value that is empty or has a comma, semicolon, line break
    or other control character; U+0000, U+000B or U+007F in the summary,
    description or a category; an empty category; a priority of -1 or 10; one
    of `due` and `start` a day and the other a time; and `due` before `start`.
    `update` also refuses a different `uid`, and `create` an empty one.
12. Changing only the title succeeds on an object whose `due` and `start` are
    already in a refused state, and on one whose description already holds a
    control character. The offending lines are unchanged.
13. `create` returns a `VCALENDAR` with `VERSION`, `PRODID` and one VTODO with
    `UID`, `DTSTAMP` and `STATUS` that decodes to the given task, for a
    title-only task, one with every field except the alarm, and an open task
    with a `completed` time.
14. `update` raises `UnreadableTask` when the original text can't be read.

### S3. Read and write alarms

1. `before_due` is correct for a duration with `RELATED=END` (zero included), a
   duration relative to the start (explicit and by default) with `DTSTART` and a
   due date, and an absolute UTC trigger at or before a timed due. For an
   all-day due with an absolute trigger it is measured from midnight in the
   household timezone.
2. `alarm` is `None` for a trigger after the due date, no due date, a
   start-relative trigger without `DTSTART`, `ACTION` values `NONE` and `EMAIL`,
   and a location alarm (`PROXIMITY` or `X-APPLE-PROXIMITY`) with a 1976
   trigger. When an unreadable `VALARM` comes before a readable one, the
   readable one is used.
3. Changing the alarm rewrites only the `TRIGGER` of the `VALARM` that was read,
   as a duration with `RELATED=END`. Its other lines (such as `X-WR-ALARMUID`)
   and every other `VALARM` are unchanged.
4. Moving `due` while keeping the alarm: an absolute trigger is rewritten so
   that decoding gives the same `before_due`; a `RELATED=END` trigger line is
   unchanged. Moving or clearing `start` with a start-relative trigger also
   keeps `before_due`, including on a `DTSTART` plus `DURATION` sample.
5. Adding an alarm to a VTODO without a readable one appends a `VALARM` with
   `ACTION:DISPLAY`, a `DESCRIPTION` and the trigger, and leaves unreadable ones
   unchanged.
6. Clearing the alarm removes every readable `VALARM`, so decoding gives `None`,
   and leaves unreadable ones unchanged.
7. A task whose alarm reads as `None`, saved with another field changed, keeps
   all its `VALARM` lines unchanged, including when `due` moves.
8. `update` and `create` raise `UnwritableTask` for an alarm on a task with no
   due date, including when `update` clears `due` and keeps the alarm, and for a
   negative `before_due`. A `before_due` of zero is accepted.
9. `create` with every field set, alarm included, decodes to the given task.
   Updating any readable sample with its decoded task still returns every line
   unchanged.

## 10. Refute findings and how each was handled

All four were accepted. None changes the design.

| Finding | Handled |
| --- | --- |
| Replacing only the differing fields' lines corrupts `due` on a `DTSTART` plus `DURATION` task | Section 5 has a `DURATION` rule for any change to `due` or `start`. S2 criterion 5 covers changing and clearing each. S3 criterion 4 covers an alarm on such a task |
| `STATUS` and `COMPLETED` are read together but written independently | Section 5 writes `STATUS` whenever the remaining lines would read as a different status, and `create` always writes it. S2 criteria 6 and 13 |
| An alarm after the due date can be written but never read back | Section 6 refuses a negative `before_due`. S3 criterion 8 |
| Other accepted values fall outside the law with no rule: (a) control characters in text | Refused, except tab and line breaks. Stripping them would change data silently. S2 criteria 11 and 12 |
| (b) Empty categories and empty `X-CALCIFY-*` values | Refused; `None` clears a property. S2 criterion 11 |
| (c) The second pass through the hour repeated when daylight saving ends | Written in UTC, for named zones too, since they have the same problem. S2 criterion 9 |

Working through them turned up three more cases, now also covered: comparing
times with plain `==` fails in the repeated hour (section 5, S2 criteria 7 and
9), and a priority outside 0 to 9 or a different `uid` would not read back (S2
criterion 11).
