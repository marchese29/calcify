# E5.5 Deadlines and schedules: epic plan

Epic: `calcify-dtz.5` (lane Domain). Date: 2027-01-01. Third version, revised
for the refute findings in section 6.

This epic gives a chore a due rule, a weekend rule, months in an
after-completion schedule, short months that fall back to their last day
(`calcify-1pp`) and a first date that is set when the chore starts [5.4]. It also
keeps the time of day when a task is postponed [6.4] (`calcify-bfd`). Numbers in
brackets are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
and the [phase plan](README.md), whose 1.1, 1.3, 1.6 and 1.8 are the contract.
The files in `docs/decisions/phase-5/` bind it too. It is planned against `main`
at `aa2afd6`, which has all of E5.4.

## 1. Stories

Each is stacked on the one before it. All are on the full track, as Dan asked
for this phase.

| Key | Story | Track |
| --- | --- | --- |
| S1 | Keep the time of day when a task is postponed to a day | full |
| S2 | Fall back to the last day in a short month | full |
| S3 | Count an after-completion schedule in months | full |
| S4 | Give a template a due rule | full |
| S5 | Move a calendar date off the weekend | full |
| S6 | Set a chore's first date when it is first made | full |

**Files.** Anything else a story needs is a finding for triage.

- S1: `src/calcify/model/schedules.py`; the docstring of `postpone_task` in
  `src/calcify/api/tasks.py`; `tests/test_schedules.py`,
  `tests/test_api_tasks.py`, `tests/test_api_tasks_caldav.py`.
- S2: `src/calcify/model/pattern.py`; `tests/test_pattern.py`,
  `tests/test_schedules.py`, and in `tests/test_api_templates.py` the case
  `no points` of `REFUSED_SCHEDULES`.
- S3: in `src/calcify/model/`, `duration.py`, `templates.py` and `schedules.py`;
  `src/calcify/api/schemas.py`; `src/calcify/db/template_encoding.py`;
  `tests/test_duration.py`, `tests/test_schedules.py`,
  `tests/test_api_schemas.py`, `tests/test_api_templates.py`,
  `tests/test_api_wire.py`, `tests/db/test_templates.py`.
- S4: in `src/calcify/model/`, `templates.py`, `schedules.py` and `instances.py`;
  in `src/calcify/api/`, `schemas.py`, `template_bodies.py`, `templates.py` and
  `wire.py`; in `src/calcify/db/`, `schema.py` and `template_encoding.py`;
  `src/calcify/reactor/actions.py`; every test and helper that builds a
  `Template`, or that sends one without a schedule; in `phase_tests/`,
  `test_phase_3.py` and the marker of `test_deadlines_and_schedules` in
  `test_phase_5.py`; `README.md`.
- S5: in `src/calcify/model/`, `templates.py`, `pattern.py` and `schedules.py`;
  `src/calcify/api/schemas.py` and `template_bodies.py`; `src/calcify/db/schema.py`
  and `template_encoding.py`; the tests of these, and those that compare a whole
  calendar schedule on the wire or in a row.
- S6: in `src/calcify/model/`, `templates.py`, `pattern.py`, `schedules.py`,
  `instances.py`, `changes.py` and `ports.py`; in `src/calcify/api/`,
  `schemas.py`, `template_catalog.py`, `templates.py`, `skip.py` and `wire.py`;
  `src/calcify/db/template_encoding.py`; `src/calcify/reactor/actions.py`;
  `src/calcify/app.py`; the tests of these, `tests/support/reactor.py`,
  `tests/reactor/helpers.py`, `tests/reactor/test_applying_edits.py`,
  `tests/reactor/test_template_edits.py`,
  `tests/test_api_events.py`, `tests/test_chores.py`; `README.md`.

`api`, `db` and `app.py` are the exceptions the phase plan agrees (section 3).
The edits in `reactor` are this lane's own. Nothing touches `calcify.state`,
`calcify.store`, `calcify.codec` or `reactor/reactor.py`.

E5.2 may still be open beside this epic. It edits `api/schemas.py`,
`api/wire.py`, `app.py` and `README.md` in other places. Whoever merges second
keeps both changes.

## 2. How it is built

### 2.1 Postponing to a day (S1)

`postponed` takes the day it is given as the number of days to move the held due
date, if that one is a time. `_days_later` already does this on the household's
calendar and keeps the time's own zone. A skipped time of day moves on by the
gap, as for schedules. All that follows uses the new due date: the check for "the
same due date", the start, the refusal of a date that can't be written.

A time given for a task due on a day, or at another time, is used as it is.
`PATCH` with a `due` is no postponement and does not change.

### 2.2 Short months (S2)

`first_point` in `calcify.model.pattern` does it, so nothing outside that module
knows.

- A `MONTHLY` or `YEARLY` pattern without `BYMONTHDAY`, `BYDAY`, `BYYEARDAY` and
  `BYWEEKNO` takes its day from the first date, and a `YEARLY` one its month too,
  unless it has `BYMONTH`. These are written out first, so there is one rule to
  handle.
- If `BYMONTHDAY` holds a day above 28, `-1` is added to it. Of the points the
  library then gives, one is kept if its day is one the pattern names, counted
  from either end, or if it is the last day of its month and the pattern names a
  greater one. The points are read one at a time and the search stops at the
  first that fits.
- So `BYMONTHDAY=29,30,31` gives one point in February, not three, and
  `BYMONTHDAY=31;BYDAY=FR` gives the last day of a month when it is a Friday.
  `INTERVAL` counts as before.
- A negative day, such as `-31`, does not fall back. The design names only the
  29th to the 31st.
- **A pattern with `BYSETPOS` is used as written** (section 4).

`check_pattern` asks the same function, so what it accepts is what is used. One
answer changes: `BYMONTH=2;BYMONTHDAY=30` now repeats, on the last day of
February. Nothing that was accepted is refused, so every stored template still
opens.

### 2.3 Months (S3)

`Months` goes in `calcify.model.duration`, beside `CalendarDuration`. `count` is
1 to 1200, and anything else is a `ValueError`. It parses and prints `P3M`, with
no sign. It adds itself to a day, with the last day of the month as the
fall-back, and raises `OverflowError` past the year 9999.

`AfterCompletionSchedule.interval` is `CalendarDuration | Months`. Months take a
`time`, as whole days do. The stored and the wire form are both the text, so no
migration is needed. The other durations (an alarm, an offset, a due window)
still refuse months.

### 2.4 The due rule (S4)

`Template.due_rule: DueRule` is required in the model. In `TemplateCreate` it is
`same_day` when left out, and in `TemplatePatch` `null` is refused.

**One type for a date.** The functions of `calcify.model.schedules` that give a
due date now give this instead, so that E5.6's preview can show both:

```python
@dataclass(frozen=True, slots=True)
class Occurrence:
    schedule_date: date
    due: DueDate | None


def first_occurrence(schedule: Schedule, rule: DueRule, *, today: date, timezone: ZoneInfo) -> Occurrence | None: ...
def next_occurrence(
    schedule: Schedule, rule: DueRule, *, finished: datetime, previous_due: DueDate | None, timezone: ZoneInfo
) -> Occurrence | None: ...
def one_time_occurrence(schedule: Schedule, rule: DueRule, *, today: date, timezone: ZoneInfo) -> Occurrence: ...
```

`None` means only that a calendar pattern has no point left before the year
10000. "No point left" and "no deadline" both have no due date, and
`next_after_skip` refuses the first only.

| Schedule | Schedule date of the first | Of the next |
| --- | --- | --- |
| Calendar | The first point from today on | The first point after the later of the day it was finished and the previous due date less the window |
| After completion | Today | The day finished plus the interval |
| None | Today | The day finished |

- **The window** moves the schedule date by whole days, and the schedule's `time`
  is put on the day that gives. So a time the clocks skip on the schedule date
  stays as it is on the due date. Where an interval in hours gives the time, the
  window moves that moment, keeping its clock time.
- **The previous due date less the window.** The window is the template's as it
  now is. If the rule is `no_deadline` the previous due date is not used, as in
  the phase plan's 1.7. Subtracting can leave the calendar at the year 1. Then
  only the day finished counts.
- **A one-time instance** has today as its schedule date, whatever the schedule,
  and the due rule applies to that. So a chore with no schedule and a `same_day`
  rule is now due today when done once.
- **A Create with an `offset`** does not look at the rule.
- With no due date there is no alarm. `with_copied` does that already.

**Template edits.** An edit of the schedule still gives open instances a new due
date, by the rule the template then has, until E5.6 replaces this. An edit of the
due rule alone writes no instance, as E5.4 did for the assignee rule.

**The migration** is one new step at the end of `MIGRATIONS`, in SQL:

```sql
UPDATE templates SET definition = json_set(definition, '$.due_rule', json(
    CASE json_extract(definition, '$.schedule.kind')
        WHEN 'none' THEN '{"kind":"no_deadline"}' ELSE '{"kind":"same_day"}'
    END
));
```

This and the one in 2.5 were tried on the SQLite in `.venv` (3.55.0).

### 2.5 The weekend rule (S5)

`CalendarSchedule` gains `weekend: WeekendRule = WeekendRule.KEEP`, as its last
field. The wire shape gains it with the same default.

`calcify.model.pattern` gives each point with the day the weekend rule moves it
to, and the comparison is on the moved day. A move is at most two days and never
changes the order, so the search starts two days before the day asked about and
takes the first point whose moved day is late enough. Without those two days, a
chore started on a Monday would miss the Saturday that moved to it.

- Points that move to the same day count once, because "after" compares moved
  days. A daily chore with `after` is due on Monday once.
- A moved day may lie before `starts`.
- The due rule is applied to the moved day and does not look at weekends itself.

The migration is one more step:

```sql
UPDATE templates SET definition = json_set(definition, '$.schedule.weekend', 'keep')
WHERE json_extract(definition, '$.schedule.kind') = 'calendar';
```

### 2.6 The first date (S6)

`CalendarSchedule.starts` is `date | None`, and the wire shape lets it be `null`
or left out. The stored form takes `null`, so no migration is needed.

**Checking a pattern without a first date.** `check_pattern` takes the first day
that the pattern allows, its `INTERVAL` aside, from a fixed day, and checks that
the pattern repeats from there. So `FREQ=DAILY;INTERVAL=7;BYDAY=MO` is accepted
without a first date, and refused with one on a Sunday, as now.

**Finding it.** Two pure functions in `calcify.model.schedules` give a schedule
with its first date filled in, and return any other schedule as it is:

- `started(schedule, today)`, for Start: the first day from today that the
  pattern allows, its `INTERVAL` aside, and that the weekend rule does not move to
  before today.
- `followed(schedule, day)`, for a Create or a skip: the first day from `day` on,
  that day included, that the pattern allows, its `INTERVAL` aside.

`first_occurrence` uses the first and `next_occurrence` the second. So both give
the right dates for a schedule with no first date, save nothing, and can serve
E5.6's preview. If the first date found can't be used with the pattern, which
takes an interval of centuries, they raise `UnwritableTask`.

**Saving it.** A new port in `calcify.model.ports`, which `TemplateCatalog`
implements and `calcify.app` hands to `TaskActions`:

```python
class FirstDates(Protocol):
    async def set_first_date(self, template: Template, starts: date) -> Template | None: ...
```

- It works under the catalog's lock. It writes only if the stored schedule equals
  that of `template`, which has no first date. That is the plan's "still `null`
  and the pattern unchanged", and stricter, as the weekend rule also decides the
  date.
- It returns the template as it then is, whether or not this call set the date,
  and `None` if there is none any more.
- **It tells the subscribers `TemplateStarted(template)`**, a new member of
  `TemplateChange`, and only if it wrote. The event stream sends it as
  `template.upserted`. The reactor already ignores every change but
  `TemplateUpdated`, so the first date never reaches open instances. A
  `TemplateUpdated` would not do: the reactor can't tell it from a member's own
  edit of `starts`, which does reach them.

**Who saves it, and when.**

| Maker | Date | Order |
| --- | --- | --- |
| Create, of its own or another template, also with an `offset` | `followed`, from the day of the completion | Saved first. Then the instance is worked out from the template that came back. If that one still has no first date, because somebody edited the schedule in between, this starts again |
| Skip | `followed`, from the day of the skip | The same. Nothing is saved if the next instance is already held, or if the skip makes none |
| Start | `started`, from today | The instance is written first. A `due` in the body changes only the instance. If the date can't be set any more, the answer is still 201 |
| Do one now | None | |
| A rewrite of an open **ordinary** instance after an edit of the schedule, where the template has no first date | As a Create would if the instance follows a finished one, else as Start would | Saved first. The first ordinary instance sets it for all |
| The same rewrite of a **one-time** instance | None | |

- A Create that finds its UID held saves nothing.
- A template that is gone when the Create saves the date is dropped like one that
  is gone when it is read.
- The row for ordinary instances is what the phase plan asks of E5.6 (1.7).
  Templates still have the setting that lets edits reach open instances, so this
  epic needs it too. Without it, the open instance and the one after it would count
  from different dates.
- **A rewrite of a one-time instance never saves a first date,** whatever its
  `prev_uid`. `Task.one_time` decides it. The instance still gets a due date as any
  open instance does (E5.4's section 5): without a predecessor, that is
  `first_occurrence` from today. If the template has no first date, the function
  works one out for that answer only.
- **`rewrites` puts the ordinary instances before the one-time ones,** so the
  first date is normally there when a one-time instance is worked out, whatever the
  order of the local copy.
- Before a rewrite saves the date, it looks the task up again. It saves only if the
  task is still an open, ordinary instance of the template. Like the other makers,
  it then works from the template that came back.

**A `PATCH` of the schedule** replaces it whole, as now. So one that leaves
`starts` out clears the first date, and a client that only changes the time has
to send it back.

## 3. The stories

2035-01-01 is a Monday. Dates are in the household's timezone,
America/Los_Angeles, unless it says otherwise.

### S1. Keep the time of day when a task is postponed to a day

1. A task due 2035-01-10 at 09:00 and postponed to the day 2035-01-15 is due
   2035-01-15 at 09:00. One with seconds keeps them.
2. Across a clock change, in both directions, it keeps the household's clock time.
   That also holds for a due date held in UTC or in another zone, and the due date
   stays in the zone it was in.
3. The day is the household's: a task due 2035-01-11T05:00Z, which is 21:00 on the
   10th, postponed to the 15th is due on the 15th at 21:00.
4. A time of 02:30 on a day when the clocks skip it becomes 03:30.
5. Postponing to the day it is already due changes nothing and writes nothing.
6. A time given is used as it is, for a task due on a day and one due at a time.
   A day given for a task due on a day, or with no due date, stays a day.
7. The start moves by the same number of days and keeps its own time of day. A
   start at the due moment is still at the due moment. A start that no longer fits
   becomes the due date.
8. A day at either end of the calendar that gives a due date that can't be written
   is refused as now, 422, and the message names the day that was asked for. A
   finished task is 409.
9. On the CalDAV test server: a task written by another client with a `DUE` and a
   `DTSTART` with a `TZID` at 09:00 and an alarm is postponed to a day through the
   API. The object has both on the new day at 09:00 with the same `TZID`, and the
   alarm as it was.
10. The commit that ends the story fixes `calcify-bfd`, and its pull request says
    so. It also says that the start keeps moving along, as the phase plan decided
    (section 4).

### S2. Fall back to the last day in a short month

Each point is the first after the one before it, in turn.

1. `FREQ=MONTHLY;BYMONTHDAY=31` from 2035-01-01 gives 31 January, 28 February, 31
   March, 30 April. In 2036 February gives the 29th. The 30th falls back only in
   February, and the 29th only in a February of 28 days.
2. `FREQ=MONTHLY` from 2035-01-31 gives the same as 1. It comes back to the 31st
   after a short month.
3. `FREQ=YEARLY` from 2032-02-29, and `FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=29`, give
   28 February 2033, 2034 and 2035 and 29 February 2036.
4. `FREQ=MONTHLY;INTERVAL=3` from 2035-11-30 gives 2036-02-29, 2036-05-30.
5. `BYMONTHDAY=29,30,31` from 2035-01-30 gives 30 and 31 January, 28 February, 29,
   30 and 31 March. `BYMONTHDAY=15,31` gives both days in each month, and
   `BYMONTHDAY=-2,31` the last two.
6. `FREQ=MONTHLY;BYMONTHDAY=31;BYDAY=FR` from 2035-01-01 gives 2035-08-31, then
   2035-11-30.
7. Patterns with days up to 28, with negative days, with `BYDAY`, `BYYEARDAY` or
   `BYWEEKNO`, and `BYMONTHDAY=28,29,30,31;BYSETPOS=-1`, give the points they give
   today. `BYMONTHDAY=-31` still skips short months.
8. Names in lower case work the same.
9. The day asked about is counted or not as `inclusive` says, also when it is a
   day that was fallen back to.
10. `FREQ=DAILY;BYMONTH=2;BYMONTHDAY=30` is now accepted.
    `FREQ=DAILY;BYMONTH=2;BYMONTHDAY=-30` is refused, and the test that the search
    is bounded uses it. The case `no points` in `tests/test_api_templates.py` moves
    to it too, so the API still has a test that a pattern with no points is 422,
    "the pattern does not repeat", and stores nothing. Everything else those two
    files accept or refuse stays.
11. A chore on the 31st done early on 2035-02-20, when its instance for 28 February
    was open, gets 2035-03-31.
12. The commit that ends the story fixes `calcify-1pp`, and its pull request says
    so.

### S3. Count an after-completion schedule in months

1. `P1M` and `P1200M` parse and print the same. `P0M`, `P1201M`, `-P1M`, `P1M2D`,
   `P1Y`, `PM` and a count of 5000 digits are refused. `PT3M` is still three
   minutes.
2. Done on 31 January 2035, one month gives 28 February. On 31 January 2036 it
   gives 29 February. On 30 November, three months give the last day of February.
   On 15 December, one month gives 15 January.
3. The day is the household's: done at 2035-02-01T05:00Z, which is 31 January, one
   month gives 28 February.
4. With a `time` the instance is due at that time on that day. The previous due
   date plays no part.
5. A skip or a completion near the year 9999 is refused or dropped like any other
   date past it.
6. `POST` and `PATCH /api/templates` take `"interval": "P3M"`. The answer, the
   snapshot and `template.upserted` have it as sent. The texts refused in 1 are
   422.
7. A due window, an alarm and an offset with `P1M` are 422.
8. A template with months reads back equal after the database is opened again. Rows
   with days and with hours still read as they did.

### S4. Give a template a due rule

**The API**

1. `POST /api/templates` with each of the three rules stores it, and the answer,
   the snapshot and `template.upserted` have it as in 1.3 of the phase plan. Left
   out it is `same_day`, also with no schedule.
2. `PATCH` with a rule replaces it, and without one keeps it. `null` is 422. A
   window of `P0D`, `-P1D`, `PT24H` or `P36526D` is 422 in both calls, and `P2W`
   and `P36525D` are taken.
3. `change_open_instances` is still 422.

**The dates.** Each is tested as a pure function, schedule date and due date.

4. A chore on the 10th from 2035-01-01 with a window of `P7D`, started on
   2035-01-02, has the schedule date 2035-01-10 and is due the 17th. Done on the
   5th, the next is due 2035-02-17. Done on the 12th, before it was due, the same.
   Done on 2035-02-10, the next is due 2035-03-17.
5. The window taken off is the template's as it now is: with the instance of 4 due
   on the 17th and the window since narrowed to `P2D`, done on the 5th, the next
   point comes after the 15th.
6. With no previous due date, or with one of another template, or with the rule
   `no_deadline`, only the day finished counts.
7. A schedule with `time` 09:00 and a window gives 09:00 on the due day, also when
   a clock change lies between. A `time` of 02:30 whose schedule date skips it is
   due at 02:30 a week later, and the other way round at 03:30.
8. An interval of 4 hours with a window of `P7D` is due at the same clock time a
   week later.
9. With no schedule, the schedule date is today for Start and the day finished for
   a Create or a skip. `same_day` is due then, a window later, and `no_deadline`
   never.
10. `no_deadline` gives no due date for all three kinds of schedule, and the
    schedule date is still there.
11. A due date past the year 9999 because of the window raises `OverflowError`. A
    previous due date in the year 1 less a window does not raise.

**Who uses it**

12. Start, a Create of the chore itself and of another chore, and a skip each
    apply the rule of the template they make an instance of. With `no_deadline`
    the instance has no due date and no alarm.
13. A skip of a `no_deadline` chore on a calendar schedule works. One whose pattern
    has no point left is still 422.
14. A Create with an `offset` is due at the offset, whatever the rule.
15. "Do one now" is due today plus the window, today for `same_day`, and never for
    `no_deadline`. That holds without a schedule too. A `due` in the body wins, for
    it and for Start.
16. An edit of the due rule alone writes no instance, also when the template lets
    edits reach open ones. An edit of the schedule gives them a due date by the
    rule.

**The migration.** Each test opens a database that has the steps before this one,
with rows in the JSON that release wrote, as the decisions of E5.4 ask.

17. A row without a schedule gets `no_deadline`, and calendar and after-completion
    rows get `same_day`. Every other field is as it was, accents and an emoji
    included.
18. For each of those rows, Start and a completion give the due date they gave
    before this story.
19. A second opening changes nothing, and a new template is stored in the shape of
    a migrated one.

**The whole**

20. Phase test 3 names `no_deadline` on its chores without a schedule, as do other
    tests that mean "no due date". Nothing else in them changes.
21. The `xfail` marker of `test_deadlines_and_schedules` is removed, and the test
    passes on Radicale and on Stalwart. Its steps do not change, and no other
    marker does.
22. The README says that a chore can be due on its date, some days later or never.

### S5. Move a calendar date off the weekend

1. The 31st of each month from 2035-01-01 with `before` gives 31 January, 28
   February, Friday 30 March, 30 April and 31 May. With `after`, 31 March gives
   Monday 2 April. With `keep` it stays.
2. A Sunday moves to the Friday before or the Monday after, and no weekday moves.
3. A Saturday chore with `before`, done on that Friday or on the Saturday itself,
   next comes on the Friday of the week after.
4. A Saturday chore with `after`, done early on the Saturday while it is due on the
   Monday, next comes a week after that Monday. Started on a Monday, it is for that
   Monday if the first date allows it.
5. Every day with `after`: done on Friday the next is Monday, and done on that
   Monday it is Tuesday. With `before`: done on Friday the next is Monday.
6. A chore on the 1st with `before` and `starts` 2035-09-01, a Saturday, is for
   2035-08-31 when started on 2035-08-15. No point before `starts` is given.
7. A window of `P7D` counts from the moved day, and its due date may fall on a
   weekend. A `time` is the time on the moved day.
8. Start, a Create and a skip each move the date. "Do one now" on a Saturday is
   due that Saturday.
9. `POST` and `PATCH /api/templates` take each of the three values. Left out it is
   `keep`, and the answer, the snapshot and the event always have it. `null`, an
   unknown value, and `weekend` on another kind of schedule are 422.
10. A calendar row from before this story, opened now, has `keep` and otherwise
    what it had, and gives the same dates. Rows of the other kinds do not change. A
    template with each value reads back equal.

### S6. Set a chore's first date when it is first made

**Patterns and the API**

1. A calendar schedule with `starts` `null`, or without it, is 201 and comes back
   as `null`, in the answer, the snapshot and the event, and after the database is
   opened again. One with a date is as before.
2. Without a first date, `FREQ=DAILY;INTERVAL=7;BYDAY=MO` is taken. A malformed
   pattern, `FREQ=DAILY;INTERVAL=99999999` and one that never falls are 422.
3. A `PATCH` that does not name the schedule keeps the first date. One that names
   it with `starts` `null`, or without `starts`, clears it.

**The dates, as pure functions.** "For" is the schedule date.

4. `FREQ=WEEKLY;INTERVAL=4;BYDAY=SA` with `after`, started on 2035-01-02: for
   2035-01-08, `starts` 2035-01-06, the next for 2035-02-05.
5. `FREQ=MONTHLY;INTERVAL=3;BYMONTHDAY=1` with `before`, started on 2035-08-15: for
   2035-08-31, `starts` 2035-09-01, the next for 2035-11-30.
6. `FREQ=MONTHLY` with `after`, started on Saturday 2035-09-15: for 2035-09-17,
   `starts` 2035-09-15, the next for 2035-10-15.
7. `FREQ=DAILY` with `before`, started on Saturday 2035-01-06: for and `starts`
   2035-01-08, as the weekend's own days would move to before today.
8. `FREQ=MONTHLY;BYMONTHDAY=31` started on 2035-02-10: `starts` 2035-02-28, the
   next for 2035-03-31.
9. `FREQ=WEEKLY;INTERVAL=4` made by another chore done on Monday 2035-01-01:
   `starts` is that Monday, and the instance is for 2035-01-29. The day is the
   household's.
10. The chore of 4 made by another chore done on 2035-01-02, its instance postponed
    from 2035-01-08 to the 15th and done that day. The next is for 2035-02-05 and
    the one after for 2035-03-05. `starts` stays 2035-01-06 throughout.

**Saving it in one step**

11. `set_first_date` stores the date and tells every subscriber `TemplateStarted`
    once. The stream sends `template.upserted` with the date.
12. It writes and tells nothing, and returns the template as it is, when the first
    date is set already, or the pattern, the weekend rule or the time changed. For
    a deleted template it returns `None`.
13. Two calls at once, with different dates: one is stored, and both get that one
    back. A database failure tells nothing.

**Who sets it**

14. Start with an empty body sets it, and both the instance and the template are
    announced. With a `due` in the body the date set is the same. A Start that is
    refused, or that the store fails, leaves it `null` and sends nothing. A later
    Start keeps the date that is set.
15. "Do one now" leaves it `null`, and the Start after it sets it.
16. A Create sets it before it writes the instance, for its own template and for
    another one. One with an `offset` sets it too, and its due date is the offset.
17. The store fails the instance after the date was saved. The retry, on a later
    day by the clock, gives the instance the same date. So does a fresh reactor
    over the same database, as after a restart.
18. The schedule is edited between the reading and the saving: the instance and the
    first date follow the new schedule. The template is deleted there: nothing is
    written.
19. Two Creates of one completion that make the same chore set one first date.
20. A skip sets it, before the instance is written. A repeated skip whose next
    instance is held, a skip of a one-time task and one of a chore that does not
    create itself set nothing. An unskip leaves the date.
21. Setting the date, by any maker, writes no open instance, also when the template
    lets edits reach them.
22. An edit that reaches open instances changes the schedule to one without a first
    date, with two ordinary instances open. One first date is set, and both get
    their due date from it. An instance that follows a completed one counts from
    that completion, and one started by hand from today.
23. The same with one-time instances. The template gets
    `FREQ=WEEKLY;INTERVAL=4;BYDAY=SA` on 2035-01-02, without a first date.
    - Only a one-time instance is open: it is due 2035-01-06, `starts` stays `null`
      and no `TemplateStarted` is told. A Start on 2035-01-16 then sets `starts` to
      2035-01-20 and is due that day.
    - An ordinary instance is open too, and follows an instance of the same
      template that was due and completed on 2034-12-20. `starts` is 2034-12-23.
      The ordinary instance is due 2034-12-23, the first point after that
      completion, though it has passed. The one-time instance is due 2035-01-20, the
      first point from today. That holds whichever of the two the local copy gives
      first.
    - A one-time instance that another client gave an `X-CALCIFY-PREV` naming a
      completed task sets nothing either.

**The whole**

24. In `tests/test_chores.py`, against the CalDAV test server: chore A is started
    and creates chore B, which is every 4 weeks without a first date. Completing
    A's instance with a direct CalDAV write gives B an instance, and
    `GET /api/events` shows B's first date. Completing that one gives an instance
    for the following point.
25. The README says that a chore without a first date gets one when it is first
    made.

No test in this epic sleeps or relies on how long something takes. The phase
plan's four examples for E5.5 (section 3) are 4, 5, 6 and 10 here, with 17 for
the restart.

## 4. Choices made here

- **The two bugs come first.** Each is small, needs no other story, and is useful
  on its own. Weekend rules come before first dates, because what Start picks
  depends on them.
- **`BYSETPOS` turns the fall-back off.** It picks by position from the days that
  are there, which is how people write "the last day of the month" without a
  fall-back, and that must not change. Applying the fall-back first would mean
  doing the library's own work again. Accepted limit: `BYMONTHDAY=31;BYSETPOS=1`
  skips short months. The client's forms make no such pattern.
- **With no schedule, a follow-up's schedule date is the day of the completion,**
  not of the write. They differ only when calcify was stopped overnight, and then
  a retry must not move the date. After completion counts the same way.
- **Under `no_deadline` a due date that somebody typed is not used** to find the
  next point. The phase plan's 1.7 says so for edits, and here it changes nothing
  a person can see, as the next instance has no date either.
- **`TemplateStarted` and not a flag on `TemplateUpdated`.** E5.6 gives
  `TemplateUpdated` what an edit asked for, and a first date is nobody's edit.
- **The whole schedule is compared before the first date is saved,** where the
  contract names the pattern. A change of the time alone makes the maker try
  again, which costs nothing and is easier to trust.
- **Accepted limit: a skip or a completion that is taken back leaves the first
  date set.** The chore has been started, and a member can clear the date.
- **Accepted limit: Start and a Create at the same moment.** Start writes its
  instance before it saves, so if the Create's date is saved first, the started
  instance can be for a day the pattern does not have. The next ones follow the
  saved date.
- **Accepted limit: the store fails the rewrite of an ordinary instance before its
  date is saved.** A one-time instance rewritten meanwhile is due by a date worked
  out for it alone. Nothing later counts from a one-time instance, so this changes
  no other date.
- **Accepted limit: the database fails after Start wrote its instance.** The
  answer is 500 like any database fault, and the instance is there. Its completion
  then sets the first date.

## 5. Handed on

- **E5.6** has `first_occurrence` and `next_occurrence` for the preview. Both take
  a schedule without a first date and save nothing. For an edit,
  `next_occurrence` takes the previous due date and one rule, so taking off the
  **old** window needs a way in: E5.6 can subtract before it calls, or add a
  parameter. It also takes over the last two rows of the table in 2.6 and the edit
  of the due rule alone (S4, 16). It may choose another due date for a one-time
  instance, but a rewrite of one must still never set a first date (1.6 of the
  phase plan).
- **The front end** has to send `starts` back whenever it changes a schedule, or
  the first date is cleared (2.6).

## 6. Refute findings

| Finding | Handled |
| --- | --- |
| S6: a schedule edit lets an open "Do one now" instance set the chore's first date | Fixed. In 2.6 the row for rewrites now covers ordinary instances only, and a new row says that a one-time instance sets nothing. Its due date is worked out without saving, and ordinary instances are written first. S6.23 is new and tests the one-time instance alone, beside an ordinary one in either order, and with a predecessor. S6.22 now says "ordinary", and the old S6.23 and S6.24 are S6.24 and S6.25. Section 5 tells E5.6 to keep the rule |
| S2: its file list misses `tests/test_api_templates.py`, which its own change breaks | Fixed. The file is in S2's list, for that one case. S2.10 moves the case to `FREQ=DAILY;BYMONTH=2;BYMONTHDAY=-30`, which `main` refuses today with the same message |
| S6.23 expects a due date for the ordinary instance that the plan's own rule does not give | Fixed in the criterion, and the rule in 2.6 stays. The ordinary instance is due 2034-12-23 and the one-time one 2035-01-20, from the one saved first date, in either order. The criterion now also gives the completed instance's template and due date, as the next point depends on both. The dates were checked with `dateutil` |
