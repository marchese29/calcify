# E4.1 Postpone: epic plan

Epic: `calcify-yjc.1` (lane Domain). Date: 2026-12-30.

This epic makes `POST /lists/{list}/tasks/{uid}/postpone` real. It moves the due
date of an open task and never touches the template [6.4]. Numbers in brackets
are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
and the [phase plan](README.md), whose 1.2 and 1.3 are the contract for the
route. It is planned against `main` at `b1b4876`, which has the contract story.

## 1. Stories

S2 is stacked on S1.

| Key | Story | Track |
| --- | --- | --- |
| S1 | Work out a postponed task | full |
| S2 | Postpone a task through the API | full |

**Files.** Anything else a story needs is a finding for triage.

- S1: `src/calcify/model/schedules.py`, `tests/test_schedules.py`,
  `tests/reactor/test_actions.py`, `tests/reactor/test_uncomplete.py`.
- S2: `src/calcify/api/tasks.py`, `tests/test_api_tasks.py`,
  `tests/test_api_tasks_caldav.py`, `tests/test_api_stubs.py`, and the Status
  paragraph of `README.md`.

Not `calcify.reactor`, `calcify.codec`, `calcify.state`, `api/schemas.py`,
`api/context.py`, `calcify.app` or `phase_tests/`. The wrong shapes of the body
are already tested in `tests/test_api_schemas.py`.

E4.3 runs beside this epic. Both replace one stub in `api/tasks.py`, move one
route in `tests/test_api_stubs.py` and change the same sentence of the README's
Status paragraph. Whoever merges second rebases and keeps both changes.

## 2. How it is built

**The rule** is the pure function of the phase plan (1.1), in
`calcify.model.schedules`, where the household's day is already worked out:

```python
def postponed(task: Task, due: DueDate, timezone: ZoneInfo) -> Task: ...
```

It returns `task` with its due date and start changed and nothing else. In this
order:

1. A task that is not open is `WrongStatus`.
2. A due date equal to the one the task has gives the task back as it is, its
   start included, whatever the start is. Nothing is then written.
3. A due date that can't be expressed in UTC and on the household's clock is
   `UnwritableTask`. A day counts as its midnight in `timezone`.
4. The start moves, as below.

**The start.**

| The task has | The start becomes |
| --- | --- |
| No start | None |
| A start and an old due date | The start moved by the days between the two due dates, if that fits. Else the new due date |
| A start and no due date | The same start, if it fits. Else the new due date |

- "Fits" is what the codec accepts: both are days or both are times, and the
  start is not after the due date, compared as instants.
- **Days are counted on the household's calendar**, for the difference between
  the due dates and for moving a start that is a time. The start keeps its time
  of day in the household's timezone across a clock change, and is given back in
  the zone it had. `CalendarDuration.after` does this. A start equal to the due
  date then stays equal when only the day changes, also if the other client
  wrote both in UTC.
- When both due dates are on one day, the start is not moved at all.
- A start that can't be moved because it would leave the calendar does not fit.
  That is not a refusal.

**Why the function refuses extreme dates itself.** `codec.update` raises
`OverflowError` for a time such as `0001-01-01T00:00:00+05:00`, which the route
would answer with 500 where the contract says 422. It was checked for this plan
that the codec writes every due date that passes step 3. The other routes keep
the fault (section 5).

**The handler** calls `Context.writer.change` with `if_match=None` and
`postponed(held, body.due, context.timezone)`, inside
`answering_refusals(takes_if_match=False)`, as `/complete` does. The change may
be made again after a refusal, so it works from the task it is given each time.
No refusal needs a new status code.

**The reactor needs no change.** `next_due` counts from the later of the
completion and the instance's own due date. The route writes past `FollowUps`,
so the kept ETag no longer matches and un-completing keeps the follow-up. S1
tests both.

## 3. The stories

### S1. Work out a postponed task

"LA" is `America/Los_Angeles`, the household's timezone unless a criterion says
otherwise.

1. A new due date replaces the old one: a later day, an earlier day, a time in
   place of a day, a day in place of a time, and a date on a task that had none.
   Every other field but the start is unchanged, the alarm, assignee, template
   and predecessor included.
2. A completed and a cancelled task are `WrongStatus`, also when the due date is
   the one they have and when it is one that can't be written.
3. The due date the task already has gives an equal task, for a day and for the
   same instant with another offset. That holds also for a task whose start is
   after its due date.
4. Each of these starts gives the result named:
   - None: none.
   - A day equal to the due day, and a day two days before it: moved by as many
     days as the due date, later and earlier.
   - A time equal to the due time, and one three hours before it, with the due
     date moved a week at the same time of day: moved a week, so still equal,
     and still three hours before.
   - A time, with the due date moved to an earlier time of day so that the moved
     start would be after it: the new due date.
   - A day when the new due date is a time, and a time when it is a day: the new
     due date.
   - With no old due date: a start that fits is kept. One after the new due
     date, or of the other kind, becomes the new due date.
5. A new time on the same day keeps the start if it is not after the new time,
   and otherwise makes it the new due date.
6. Clock changes: a task due and starting at 09:00 LA on 2027-03-12 and
   postponed to 09:00 on 2027-03-15 starts at 09:00 LA too, whether its times
   are in LA or in UTC, and the start keeps the zone it had. The same holds from
   2027-11-05 to 2027-11-08.
7. The days are the household's: with an old due date of
   2027-01-05T02:00:00Z, which is 4 January in LA, and a new one of noon LA on
   6 January, a start on 3 January at noon LA moves two days, to 5 January.
8. `0001-01-01T00:00:00+05:00` and `9999-12-31T23:30:00-05:00` are
   `UnwritableTask`, with a message that names the date and is not Python's. So
   is the day 0001-01-01 for a household in `Europe/Berlin`. A start that would
   move before the year 1 becomes the new due date and raises nothing.
9. The codec can write what the function returns: for each case of 4 and 5,
   `codec.update` of the original object with the result reads back as the same
   due date and start.
10. Through the reactor, on `FREQ=WEEKLY;BYDAY=TU` from 2027-01-05: an instance
    due Tuesday 2027-01-19 is postponed to Wednesday 2027-01-27, past the next
    point, and completed on 2027-01-20. The next instance is due 2027-02-02,
    neither 2027-01-26 nor any day before the postponed date. Postponed to
    Thursday 2027-01-21 and completed that day, it is followed by one due
    2027-01-26. The stored template is unchanged.
11. A follow-up that was postponed stays when its predecessor is un-completed
    [6.7]: a new case of `test_a_follow_up_that_was_touched_stays`, whose touch
    uses `postponed`.

### S2. Postpone a task through the API

Over the in-memory store unless a criterion says otherwise.

1. Postponing an open task gives 200 and a `WriteResult` with its list, UID and
   new ETag. The stored task has the new due date and is otherwise as it was. A
   subscriber of the local copy has one `TaskUpdated`, already there when the
   response arrives, which becomes a `task.upserted` event. It is tried with a
   day and with a time, for a one-off and for an instance.
2. No template event is sent, and the stored template is unchanged.
3. The start follows the due date, in one case that would be refused if it
   stayed. The rest of the rule is S1's and is not repeated here. The case has
   a due time close to midnight, so that it fails if the handler does not use
   `Context.timezone`.
4. Postponing to the due date the task has gives 200 with the current ETag.
   Nothing is written or published.
5. A completed and a cancelled task are 409, also with a due date that can't be
   written. Nothing is written.
6. An unknown list and an unknown UID are 404, also with a due date that can't
   be written.
7. `0001-01-01T00:00:00+05:00` and `UnwritableTask` from the store are 422,
   `StoreError` is 502, and none of them publishes anything.
8. A stale `If-Match` is ignored.
9. When another client changed the title and the start first, the call gives
   200: the title is theirs, and the new start is worked out from their start.
   When another client completed the task first, the answer is 409, and when it
   deleted the task, 404. A write refused three times is 409.
10. Without a session, and with a dead one, the answer is 401.
11. On a real CalDAV server, for an object with `DTSTART` equal to `DUE`, an
    alarm five minutes before the due date and a line calcify doesn't model:
    after postponing, `DUE` and `DTSTART` are both the new time, the alarm's
    `TRIGGER` and the unknown line are as they were, and the ETag in the
    response is the server's. An alarm too long before the new due date to be
    written is 422, and the object is unchanged.
12. The route's two cases leave `tests/test_api_stubs.py` and it joins
    `IMPLEMENTED`. The README's Status paragraph says that postponing is
    implemented.

The Stalwart end gate applies, because S2 adds a test on the CalDAV server.

The phase test keeps its marker, which E4.2 removes. If
`phase_tests/test_phase_4.py` has merged by then, S2 runs it once with
`--runxfail`. It should get through step 3 and stop at step 4, which needs skip.
S2 owns an earlier stop that calcify causes.

## 4. Choices made here

- **Postponing to the same due date changes nothing**, even beside a start that
  could not be written next to it. The task was not moved, and calcify leaves
  what another client wrote alone. A follow-up "postponed" this way was not
  touched, so un-completing still deletes it.
- **The start keeps its own zone but moves on the household's calendar.** The
  codec counts an alarm's days the same way.
- **No bound on how far away a due date may be.** A far year writes a large
  `VTIMEZONE`, which is `calcify-avp`, and the other routes allow it too.

## 5. Handed on

Neither is in this epic's files, and neither blocks a story.

- **Storage.** `codec.create` and `codec.update` still raise `OverflowError` for
  a due time that has no UTC form, so `POST` and `PATCH` on a task and
  `POST /templates/{id}/instances` answer 500. The E3.8 plan (section 5) found
  this and asked for a bead, and `bd search overflow` finds no open one.
- **E4.2.** By reading `TaskActions._rewrite`, a schedule edit sets the due date
  of an open instance and leaves its start. For an instance that another client
  gave a start, the result may not be writable, and the rewrite is then dropped
  with a warning, its new title and notes included. The rule for the start in
  `postponed` would fit there too. E4.2 edits the due date part of that code
  (phase plan, 1.4), so it can decide whether to take this or file a bead.
