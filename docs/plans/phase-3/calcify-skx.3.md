# E3.3 Schedules: epic plan

Epic: `calcify-skx.3` (lane Domain). Date: 2026-12-30.

This epic turns a schedule into due dates. A schedule that can't give any is
refused when it is constructed, and four pure functions give the next due date,
the first one, the one for an offset, and the new instance itself. Nothing
calls them yet: E3.8 and E3.5 do. Numbers in brackets are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
[5.3, 5.4] and the [phase plan](README.md), whose 1.3 is the contract for all of
it. It is planned against `main` at `cd2a6d0`, which has the contract story.
`docs/decisions/phase-3/` does not exist yet. Second version: section 7 says how
the finding on the first was handled.

## 1. Stories

| Key | Story | Track | Stacked on |
| --- | --- | --- | --- |
| S1 | Refuse schedules that can't give due dates | full | main |
| S2 | Work out due dates and build new instances | full | S1 |

**Files.** Anything else a story needs is a finding for triage.

- S1: `pyproject.toml`, `uv.lock`, `src/calcify/model/templates.py`, a new
  `src/calcify/model/pattern.py`, a new `tests/test_pattern.py`, and a new
  `tests/test_schedules.py`.
- S2: a new `src/calcify/model/schedules.py` (`next_due`, `first_due`,
  `offset_due`), a new `src/calcify/model/instances.py` (`new_instance`),
  `pattern.py` if it needs a lookup added, `tests/test_schedules.py`, and a new
  `tests/test_instances.py`.

`pattern.py` holds everything that knows `dateutil`. It imports nothing from
`templates.py`, which imports it, so it raises a plain `ValueError` that
`CalendarSchedule` turns into `InvalidSchedule`. `calcify.model` stays free of
I/O and never reads the clock.

## 2. What the library does, and what follows

Tried on the home box with the locked `python-dateutil` 4.0.0.

| Pattern | What `rrulestr` does | So |
| --- | --- | --- |
| `FREQ=DAILY;INTERVAL=0` | Searching never returns | Check `INTERVAL` before any search |
| `FREQ=DAILY;BYMONTH=2;BYMONTHDAY=30` | Finds nothing after 5.3 seconds, at the year 9999 | Bound the search (below) |
| `FREQ=DAILY;INTERVAL=99999999` | One point, then none | Ask for two points |
| `FREQ=MONTHLY;BYMONTHDAY=0` | Ignores the 0, so every day matches | Limit every number (below) |
| `FREQ=MONTHLY;BYDAY=1MO,8MO` | Gives points from January to November, then raises `IndexError` in December | Limit the number in `BYDAY` (below) |
| `FREQ=YEARLY;BYDAY=60MO`, `FREQ=MONTHLY;BYDAY=1MO,-60MO` | `IndexError` on the first search | The same limit |
| `FREQ=YEARLY;BYMONTH=1,13;BYDAY=1MO` | `ValueError` on the first search | Limit every number (below) |
| `FREQ=WEEKLY;BYDAY=1TU` | Ignores the 1 | Refuse the number (RFC 5545 allows it only in monthly and yearly rules) |
| `FREQ=WEEKLY;BYDAY=SA` | `ValueError` when a search reaches the end of year 9999; most patterns just stop | Treat it as no point left (section 3) |
| `DTSTART:...` lines, an `RRULE:` prefix, several lines, a part given twice | Accepts them; the last of a repeated part wins | Check the text before the library sees it |
| `BYEASTER=0` | Accepts it, though it is not in RFC 5545 | Refuse unknown parts |
| `BYDAY=TU` with no `FREQ` | `TypeError` | Check for `FREQ` |

**Checking the text.** Parts are split at `;`, and each is `NAME=VALUE`, named
once. The names allowed are `FREQ`, `INTERVAL`, `BYMONTH`, `BYMONTHDAY`,
`BYYEARDAY`, `BYWEEKNO`, `BYDAY`, `BYSETPOS` and `WKST`, so the refusals the
phase plan lists need no code of their own. A value holds only ASCII letters,
digits, `,`, `+` and `-`. Case doesn't matter. `INTERVAL` is at least 1.

**Limiting the numbers.** Every number in a list is checked in the text, before
the library sees it. The two-point check below can't do this: `1MO,8MO` passes
it and fails months later, inside the reactor. One table holds the limits:

| Part | Allowed |
| --- | --- |
| `BYMONTH` | 1 to 12 |
| `BYMONTHDAY` | 1 to 31, either sign |
| `BYYEARDAY`, `BYSETPOS` | 1 to 366, either sign |
| `BYWEEKNO` | 1 to 53, either sign |
| Number in `BYDAY`, monthly | 1 to 5, either sign |
| Number in `BYDAY`, yearly with `BYMONTH` | 1 to 5, either sign, because it counts within the month |
| Number in `BYDAY`, yearly without `BYMONTH` | 1 to 53, either sign |
| Number in `BYDAY`, daily or weekly | None |

Every number the `BYDAY` rows allow, with every weekday, was run through a full
400-year cycle without an error: monthly, yearly, and yearly with
`BYMONTH=12` and `BYMONTH=1,2`. By the repetition below, that covers every year
before the last.

**Bounding the search.** `dateutil` can't be told to stop, except by the end of
the calendar. The Gregorian calendar repeats exactly every 400 years, weekdays
included, so a pattern has the same points when its start moves by a multiple
of 400. The check moves `starts` 7600 years on, which leaves 200 to 499 years
to search. Measured, the worst patterns take 0.25 to 0.46 seconds. Only the
check moves the start: due dates are looked up from the real one.

This settles three things the phase plan leaves open:

- `starts` must be in the years 1900 to 2199. Outside it is `InvalidSchedule`.
  Every lookup walks from `starts`, and a typo such as year 0027 would block
  the server for about 2 seconds each time.
- A pattern needs **two** points in that window, not one. A pattern with one
  point can't repeat. No chore has points more than 200 years apart.
- An `interval` longer than 36525 days, or its seconds' worth, is
  `InvalidSchedule`. Otherwise the sum could pass the year 9999 and raise
  `OverflowError` when the chore is completed.

## 3. Choices for the due dates

- **A time of day that is skipped or repeated.** When clocks go forward, a
  schedule's 02:30 becomes 03:30, the same instant that
  `CalendarDuration.after` gives. When they go back, it is the first 01:30.
- **Whole days** means `seconds == 0`. So `P1D` gives a day, and `PT24H` gives a
  time and takes no `time` of day. An offset of zero is the day of completion.
- **Every time returned** is in the household's timezone with no fraction of a
  second, because the codec refuses a fraction.
- **`offset_due`** has no schedule to refuse its offset. An offset that passes
  the year 9999 raises `OverflowError`, and the docstring says so. E3.5 treats
  it as a step that can't work (phase plan, 1.5).
- **No point left.** `next_due` gives `None` for a calendar schedule only if
  nothing is left up to the end of year 9999, which takes a `previous_due` near
  it. The library's `ValueError` there also means `None`; the lookup in
  `pattern.py` handles it. A lookup from a far-off `previous_due` is slow, up to
  7 seconds for a daily pattern. Only a date like year 9999 set in another
  client does that, and it is accepted.

## 4. S1: Refuse schedules that can't give due dates

Track: full. Adds `python-dateutil` as a direct dependency (`>=4.0.0,<5`) with
the lock updated, the pattern checks of section 2, and a `__post_init__` on
`CalendarSchedule` and `AfterCompletionSchedule`. `basedpyright` already knows
the library's types, so no stub package is needed.

Acceptance criteria:

1. `CalendarSchedule` accepts, with `starts` 2027-01-05: `FREQ=DAILY`,
   `FREQ=WEEKLY;BYDAY=TU`, `FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,TH;WKST=SU`,
   `FREQ=MONTHLY;BYDAY=-1FR`, `FREQ=MONTHLY;BYMONTHDAY=-1`,
   `FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=1`,
   `FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=29` and `freq=daily`.
2. It raises `InvalidSchedule` for each of these texts: empty, `FREQ=DAILY;`,
   `BYDAY=TU`, `FREQ=HOURLY`, `FREQ=SECONDLY`, `RRULE:FREQ=DAILY`, a
   `DTSTART` line before the rule, two rules on two lines, `FREQ` given twice,
   `FOO=1`, `BYEASTER=0`, `BYDAY=XX`, a space before `FREQ`, and each of
   `COUNT`, `UNTIL`, `BYHOUR`, `BYMINUTE` and `BYSECOND` added to
   `FREQ=DAILY`.
3. It raises `InvalidSchedule` for `INTERVAL=0`, `INTERVAL=-1`, and a number
   outside section 2's limits, alone and in a list after a good one:
   - 0 and one past the limit, with each sign, in `BYMONTHDAY`, `BYYEARDAY`,
     `BYWEEKNO` and `BYSETPOS`; 0, 13 and -1 in `BYMONTH`.
   - With `starts` 2027-01-01: `FREQ=MONTHLY;BYDAY=1MO,8MO`,
     `FREQ=MONTHLY;BYDAY=1MO,6MO`, `FREQ=MONTHLY;BYDAY=1MO,-60MO`,
     `FREQ=YEARLY;BYDAY=60MO`, `FREQ=YEARLY;BYDAY=1MO,54MO`,
     `FREQ=YEARLY;BYMONTH=12;BYDAY=1MO,8MO` and
     `FREQ=YEARLY;BYMONTH=3;BYDAY=1MO,6MO`.
   - `FREQ=MONTHLY;BYDAY=0MO`, `FREQ=DAILY;BYDAY=1TU` and
     `FREQ=WEEKLY;BYDAY=1TU`.

   The limits themselves are accepted: `FREQ=MONTHLY;BYDAY=5MO` and `-5MO`,
   `FREQ=YEARLY;BYDAY=53MO` and `-53MO`, and
   `FREQ=YEARLY;BYMONTH=3;BYDAY=5MO`.
4. It raises `InvalidSchedule` for patterns with no points:
   `FREQ=DAILY;BYMONTH=2;BYMONTHDAY=30`, `FREQ=DAILY;BYSETPOS=2`, and
   `FREQ=DAILY;INTERVAL=7;BYDAY=MO` starting on a Sunday. It does so too for
   `FREQ=DAILY;INTERVAL=99999999`, which has one.
5. The first pattern of criterion 4 is refused in under 2 seconds. The library
   alone takes 5 on the home box.
6. `starts` of 1899-12-31 and 2200-01-01 are `InvalidSchedule`; 1900-01-01 and
   2199-12-31 are accepted with `FREQ=DAILY`.
7. `AfterCompletionSchedule` raises `InvalidSchedule` for an interval of zero,
   a negative one, `PT24H` with a `time`, `P1DT2H` with a `time`, 36526 days,
   and more than 36525 days' worth of seconds. It accepts `P4D` with and
   without a `time`, `PT4H` without one, and 36525 days.
8. Every refusal is an `InvalidSchedule`: no `TypeError`, `OverflowError`,
   `IndexError` or other `ValueError` gets out, also for an `INTERVAL` and a
   `BYDAY` number of 5000 digits.
9. `uv sync --locked` passes, and `python-dateutil` stays at the version locked
   before.

## 5. S2: Work out due dates and build new instances

Track: full. Adds the four functions of phase plan 1.3 with its signatures.
"LA" is `America/Los_Angeles`, the timezone passed in. Tests compare offsets
as well as clock times, since `==` in one zone ignores which 01:30 is meant.

Acceptance criteria for `next_due` with a calendar schedule
(`FREQ=WEEKLY;BYDAY=TU` from 2027-01-05 unless said):

1. Due Tuesday 2027-01-05 and completed on Monday the 4th: 2027-01-12.
2. Due 2027-01-05 and completed on Wednesday the 13th: 2027-01-19.
3. No `previous_due`, completed on Tuesday 2027-01-05: 2027-01-12.
4. The day of completion is the household's: no `previous_due`, completed at
   2027-01-05T07:30Z, which is Monday in LA: 2027-01-05.
5. So is the day of `previous_due`: with `FREQ=DAILY`, due at
   2027-01-06T02:00Z (the 5th in LA) and completed on the 4th: 2027-01-06.
6. `INTERVAL` counts from `starts`: every second Tuesday, completed on
   2027-01-05, gives 2027-01-19, and completed on the 12th gives the 19th.
7. `FREQ=MONTHLY` from 2027-01-31, completed that day, gives 2027-03-31.
   Completed before `starts`, a schedule gives its first point.
8. With `time` 19:30, criterion 1 gives 2027-01-12T19:30-08:00.
9. With `FREQ=DAILY` and `time` 02:30, the point on 2027-03-14 is 03:30-07:00.
   With `time` 01:30, the point on 2026-11-01 is 01:30-07:00 (with `starts`
   before it).

For the other schedules and functions:

10. After completion, `P4D`, completed at 2027-01-05T07:30Z: the day
    2027-01-08. With `time` 08:00: 2027-01-08T08:00-08:00. `previous_due`
    changes neither.
11. `offset_due`, completed at 2027-03-13T12:00-08:00: `P1D` gives the day
    2027-03-14, `PT24H` gives 2027-03-14T13:00-07:00, and `P1DT2H` gives
    2027-03-14T14:00-07:00. An offset of zero gives the day 2027-03-13.
12. `offset_due` of `PT1H`, completed at 2026-11-01T08:30Z, gives the second
    01:30 (01:30-08:00). A completion with microseconds gives a time without.
13. `next_due` with an after-completion interval of `PT4H` equals `offset_due`
    of it.
14. `first_due` for a calendar schedule: `today` when it is a point, the next
    point when it isn't, and the first point when `today` is before `starts`.
    `time` is applied.
15. `first_due` after completion: `today`, or `today` at `time`. For `PT4H` it
    is `today`.
16. `NoSchedule` gives `None` from both functions.
17. `new_instance` gives an open `Task` with the template's title, notes,
    priority, tags and alarm, its id as `template_id`, and the `uid`,
    `list_id`, `due`, `assignee` and `prev_uid` passed in. The list is the one
    passed, also when it isn't the template's. `etag` is empty, as in
    `POST /lists/{list}/tasks`, and there is no start or completion time.
18. With `due` of `None`, `new_instance` leaves the alarm out.
19. `codec.create` can write what `new_instance` gives, with a day, with a time
    and with no due date, from a template that has an alarm.
20. `next_due` gives `None`, and raises nothing, for `FREQ=WEEKLY;BYDAY=SA` and
    a `previous_due` of 9999-12-31. That search takes about 2 seconds.
21. Numbered weekdays keep working past the first months:
    `FREQ=MONTHLY;BYDAY=1MO,5MO` from 2027-01-01, completed on 2027-12-31, gives
    2028-01-03, and `FREQ=YEARLY;BYDAY=53FR` gives 2032-12-31.

## 6. Handed to later epics

- **E3.8** tests that a refused schedule is 422 through the API. The cases of
  section 2 that `InvalidSchedule` adds to the phase plan (the years of
  `starts`, the second point, the longest interval, the limits on numbers) come
  with it.
- **E3.2** constructs schedules when it loads templates, which runs the checks
  again. That is fast for any pattern that was accepted.
- **E3.5** handles `OverflowError` from `offset_due`.

## 7. How the finding was handled

**S1 accepts patterns that later crash `next_due` with `IndexError`.** Accepted,
after reproducing every case in it.

- The number in `BYDAY` is limited in the text, with the limits the finding
  gives, including 5 for yearly with `BYMONTH`: `BYMONTH=12;BYDAY=1MO,8MO`
  crashes there too. Section 2 has the rows and the table, and S1's criteria 3
  and 8 have the tests.
- The other numbered parts were tried as well. None crashes after the first
  search, but a bad `BYMONTH` next to a numbered `BYDAY` raises `ValueError`,
  and the rest ignore a bad number. They get limits in the same table, which
  replaces the separate rule against 0.
- The same check turned up a crash the finding doesn't name: a weekly pattern
  can raise `ValueError` at the end of year 9999, where the first version
  promised `None`. Section 3 and S2's criterion 20 cover it.
