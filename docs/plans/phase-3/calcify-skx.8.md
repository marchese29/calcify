# E3.8 Start a template: epic plan

Epic: `calcify-skx.8` (lane Server). Date: 2026-12-30.

This epic makes `POST /templates/{id}/instances` real. It also tests that a
schedule E3.3 refuses is a 422 through the template routes. Numbers in brackets
are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
[5.6, 6.7, 7.2] and the [phase plan](README.md), whose 1.3 and 1.6 are the
contract for the route. The files in `docs/decisions/phase-3/` bind it too. It
is planned against `main` at `66bf49e`, which has E3.1, E3.2, E3.3 and the
phase test.

## 1. Stories

S2 is stacked on S1.

| Key | Story | Track |
| --- | --- | --- |
| S1 | Start a template | full |
| S2 | Test refused schedules through the template routes | light |

S2 is light because it changes only tests. The refusal itself is E3.2's and
E3.3's code, and section 2 settles the one open question about it.

**Files.** Anything else a story needs is a finding for triage.

- S1: in `src/calcify/api/`, `templates.py`, `context.py`, `wire.py` and
  `tasks.py` (only to share `_written`); in `src/calcify/app.py`, only what
  builds the `Context`; `tests/conftest.py`, `tests/test_api_stubs.py`,
  `tests/test_startup.py`, new `tests/test_api_instances.py` and
  `tests/test_api_instances_caldav.py`; the Status paragraph of `README.md`.
- S2: `tests/test_api_templates.py`.

Not `calcify.model`, `calcify.state`, `calcify.codec`, `api/schemas.py`,
`phase_tests/` or `tests/test_api_events.py`. E3.4 runs beside this epic, and it
edits `calcify.state` and `tests/test_api_events.py`.

## 2. How it is built

**The timezone.** `Context` gains a required field `timezone: ZoneInfo`, after
`templates`. `calcify.app` passes the config's. "Today" is the day that
`Context.clock` gives in that zone.

**The handler**, in this order:

1. Read the template from the database. None is `NoSuchTemplate`, so 404.
2. Read the members.
3. Build the task with `new_instance`: a random UUID, the body's list or else
   the template's, the body's due date or else `first_due`, no assignee and no
   predecessor. Then `assign` checks the assignee and sets it.
4. Write it with `Context.writer.create`.

Both database reads run in the threadpool, as in the other template routes.
Nothing is told to the reactor: a new open instance fires nothing.

**An unknown list is 422 here**, though `POST /lists/{list}/tasks` answers 404,
because there the list is part of the path. The writer raises `NotFound` for
it. The handler turns a `NotFound` from the write, and only from the write, into
`UnknownId`. So there is one check, and a list that goes away just before the
write gives the same answer. It covers the template's own list too, which may
have been deleted since the template was saved.

**The alarm** follows the due date the instance gets, not the schedule.
`new_instance` does that already.

**`WriteResult`.** The private `_written` in `api/tasks.py` moves to
`api/wire.py` under a public name, and both modules use it.

**The message of an `InvalidSchedule`** goes to the client as `detail`, as it
does now. The E3.3 decisions left this to E3.8. The messages are written for the
value at fault, and a member who typed a pattern needs them. One is not
calcify's own: a bad `WKST` gives `dateutil`'s "invalid 'WKST': XX". It leaks
nothing, so it does not hold this epic up. No test here pins it, and section 5
hands it on.

## 3. The stories

### S1. Start a template

Tests run over the in-memory store, with the clock and timezone set, unless a
criterion says otherwise. "LA" is `America/Los_Angeles`.

1. `{}` for a template with every task field set gives 201 and a `WriteResult`
   with the list, UID and ETag of the stored task. The stored task is open, in
   the template's list, with the template's title, notes, priority and tags and
   its id as `template_id`. It has no assignee, predecessor, start or
   completion time. The UID is a random (version 4) UUID.
2. `null` for each of `list_id`, `due` and `assignee` gives the same as leaving
   it out.
3. Each of `list_id`, `due` and `assignee` in the body is used, alone and all
   together. `due` is tried as a day and as a time.
4. With `due` left out, the due date is, for:
   - no schedule: none.
   - after completion, `P4D`: today, and today at its `time` if it has one.
   - `FREQ=WEEKLY;BYDAY=TU`: today on a Tuesday, the next Tuesday on another
     day, and the first Tuesday from `starts` when that is still to come.
5. "Today" is the household's day. At 2027-01-15T07:59:59Z in LA, `P4D` is due
   2027-01-14, and one second later 2027-01-15.
6. For a template with an alarm: an instance with a due date has the alarm, also
   when the due date comes from the body and the template has no schedule. An
   instance with no due date is created without it.
7. Starting twice gives two open instances with different UIDs [6.1].
8. When the response arrives, a subscriber of the local copy has the new task
   as its one change. No template event is sent, and the stored template is
   unchanged.
9. 404 for an unknown template and for a deleted one, also when the body names
   an unknown list or member. 422 for a body with a wrong shape, also for an
   unknown template.
10. 422, with nothing stored and nothing published, for: an unknown `list_id`;
    an unknown assignee; a removed member; and `{}` for a template whose own
    list is gone. That last template still starts when the body names a list
    that exists.
11. `UnwritableTask` from the store is 422 and `StoreError` is 502, and neither
    publishes anything.
12. Without a session, and with a dead one, the answer is 401, also for a body
    with a wrong shape.
13. On a real CalDAV server: a started template with a due time and an alarm is
    an object with `X-CALCIFY-TEMPLATE`, `DUE` and a `VALARM`, and without
    `X-CALCIFY-PREV`. The ETag in the response is the server's. An alarm too
    long before the due date to be written (`P800000D`) is 422 and stores
    nothing.
14. The running app takes the timezone from the config: the attached
    `Context.timezone` is the zone the config file names, in a test that uses
    one other than the fixtures' LA.
15. The route's case leaves `tests/test_api_stubs.py`, and the README's Status
    paragraph says that starting a template is implemented. The tests of the
    task routes pass unchanged.

The phase test keeps its marker, which E3.7 removes. Run it once with
`--runxfail`: it should get through step 3 and stop at step 4, which needs the
reactor. S1 owns an earlier stop that calcify causes. Because S1 adds a test on
the CalDAV server, the Stalwart end gate applies.

### S2. Test refused schedules through the template routes

The tests of E3.2 make the schedule's constructor raise, because E3.3 had not
merged. Real schedules replace that.

1. Each of these is 422 on `POST /templates` and on `PATCH /templates/{id}`.
   Nothing is stored or changed, and no event is sent. The start is 2027-01-05
   unless given.
   - Calendar: `FREQ=WEEKLY;BYDAY=TU;COUNT=3`; `FREQ=HOURLY`;
     `FREQ=DAILY;INTERVAL=0`; `FREQ=MONTHLY;BYDAY=1MO,8MO`; no points,
     `FREQ=DAILY;BYMONTH=2;BYMONTHDAY=30`; only one point,
     `FREQ=YEARLY;INTERVAL=500`; and `FREQ=DAILY` starting on 1899-12-31 and on
     2200-01-01.
   - After completion: `PT0S`, `-P1D`, `P36526D`, and `PT4H` with a `time`.
2. `detail` is the message of the `InvalidSchedule`: for the pattern with
   `COUNT` it names `COUNT`, and for the start in 1899 it names that day.
3. A `PATCH` that names a refused schedule and a new title changes neither.
4. A refused schedule for an unknown template is 404 on `PATCH`, now with a real
   pattern.
5. The fixture that makes the constructor raise is gone, and no test in the file
   replaces a model type.

## 4. Choices made here

- **A due date in the body may be in the past.** A one-off task may have one
  too, and overdue is for people to handle [6.4].
- **A template that already has open instances can be started again.** The Start
  button is for a template that isn't running, but the design lets a template
  have any number of open instances [6.1].
- **`first_due` runs on the event loop.** The slowest patterns measured, daily
  ones that start in 1900, take about 0.12 seconds on the home box. Saving a
  template already checks its pattern there, which takes up to 0.46.
- **No handling for a calendar schedule with no first point, or for
  `OverflowError` from `first_due`.** Both need a clock near the year 9999,
  since every accepted pattern repeats and starts before 2200.

## 5. Handed on

Neither is in this lane's files, and neither blocks a story.

- **Storage.** A due time within a day of either end of the calendar, such as
  `0001-01-01T00:00:00+05:00`, makes `codec.create` raise `OverflowError`
  instead of `UnwritableTask`. `POST /lists/{list}/tasks` answers 500 for it
  today, and this route will too, where the phase plan (1.6) says 422. The fix
  belongs in the codec, which then corrects both routes. It needs a bead.
- **Domain.** `calcify.model.pattern` passes on `dateutil`'s message for a bad
  `WKST`, against the review rule in the E3.3 decisions. It needs its own check
  beside those of the other parts.
