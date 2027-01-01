# Phase 5: Server features for the web client

Phase epic: `calcify-dtz`. Date: 2026-12-31. Third version, revised for both
rounds of refute findings in section 5.

This plan covers the phase only. It fixes the contract the lanes share, the
phase test, and the order of the epics. Each epic gets its own plan in this
folder when it starts. It ranks below the
[design](../../design/2026-11-21-caldav-storage.md); numbers in brackets are
design sections. The breakdown is
[here](../../design/2026-12-29-implementation-breakdown.md).

What phase 5 adds: everything the web client's wireframes need and the server
lacks. Every call moves under `/api`, and `/` serves the front end.

Dan asked for the full review loop only in this phase, so every story is on the
full track, the contract's included.

## 1. Contract

The Domain lane owns the contract, epic E5.1 (`calcify-dtz.1`), as two stories
(1.9). Only the Domain lane changes `calcify.model`, apart from the exceptions
named in section 3.

**What lands with the contract, and what lands later.** The contract's stories
add the `/api` prefix, the new types, the new fields of a task and the stub
routes. A new field of a request, of a template or of a working route's answer
lands with the epic that makes it work, in exactly the shape given here. Until
then a body that names it is 422, as any unknown field is. So main never accepts
a field and ignores it, and never holds a template setting it can't store.

### 1.1 Model types

| Type | Shape | Lands in |
| --- | --- | --- |
| `TaskState` | `StrEnum`: `IN_PROGRESS = 'in-progress'`, `BLOCKED = 'blocked'` | E5.1 |
| `Task.state` | `TaskState \| None = None`. `X-CALCIFY-STATE` as held, whatever the status. `None` is to do. It counts only while the task is open [6.10] | E5.1, read and written from E5.3 |
| `Task.blocked_reason` | `str \| None = None`. The first `COMMENT`, and only while `state` is blocked | E5.1, read and written from E5.3 |
| `Task.one_time` | `bool = False`. `X-CALCIFY-ONE-TIME:yes` | E5.1, read and written from E5.4 |
| `SameDay`, `DueWindow`, `NoDeadline` | No fields; `length: CalendarDuration`, whole days and more than zero; no fields | E5.1 |
| `DueRule` | `SameDay \| DueWindow \| NoDeadline`: the template's due rule [5.4] | E5.1 |
| `ActionDue` | `ScheduleDue \| OffsetDue`. Today's `DueRule`, renamed to free the name. Its JSON does not change | E5.1 |
| `WeekendRule` | `StrEnum`: `KEEP = 'keep'`, `BEFORE = 'before'`, `AFTER = 'after'`. The weekend is Saturday and Sunday | E5.1 |
| `Task.created`, `Task.modified` | `datetime \| None = None`, read from the native `CREATED` and `LAST-MODIFIED` (1.5). Not sent to the client as they are | E5.4 |
| `Template.assignee` | `AssigneeRule`. `CreateAction.assignee` goes away | E5.4 |
| `Template.due_rule` | `DueRule` | E5.5 |
| `CalendarSchedule.weekend` | `WeekendRule = KEEP` | E5.5 |
| `CalendarSchedule.starts` | Becomes `date \| None`. The pattern's first date, before the weekend rule. `None` until the chore's first ordinary instance is made (1.6) | E5.5 |
| `Months` | `count: int`, 1 to 1200. `AfterCompletionSchedule.interval` becomes `CalendarDuration \| Months`. `CalendarDuration` itself gains no months, because an iCalendar `DURATION` has none | E5.5 |
| `TemplateUpdated.change_open_instances` | `bool`: what this edit asked for. `Template.apply_edits_to_open_instances` goes away | E5.6 |
| `CalDavConfig.only_lists` | `tuple[ListId, ...] = ()`: the lists to manage. Empty means all but `exclude_lists` [3.2] | E5.2 |

### 1.2 Routes

Every path in this table is under `/api`, and needs a session. Any member may
call it. 401 comes first, then the refusals in the order given.

| Route | Request | Success | Refusals | Epic |
| --- | --- | --- | --- | --- |
| `PATCH /lists/{list}/tasks/{uid}` | `TaskPatch` gains `state` and `blocked_reason` | 200, `WriteResult` | As now, and 422 for a reason on a task the patch does not leave blocked | E5.3 |
| `POST /lists/{list}/tasks/{uid}/skip` | No body | 200, `SkipResult` | As now | E5.3 |
| `POST /lists/{list}/tasks/{uid}/unskip` | `If-Match` | 200, `WriteResult` of the reopened task | 404. 412 stale. 409 the task is not cancelled. 502 | E5.3 |
| `POST /templates` | `TemplateCreate` gains `assignee` (E5.4) and `due_rule` (E5.5), and loses `settings` (E5.6) | 201, `Template` | As now | E5.4 to E5.6 |
| `PATCH /templates/{id}` | `TemplatePatch`, the same, and the required `change_open_instances: bool` | 200, `Template` | As now | E5.4 to E5.6 |
| `POST /templates/{id}/instances` | `InstanceCreate` gains `one_time: bool = false` | 201, `WriteResult` | As now | E5.4 |
| `GET /tasks/finished` | `since`, a time with an offset, required. `template`, optional | 200, a list of `FinishedTask`, newest first | 422 no usable `since` | E5.4 |
| `POST /schedules/preview` | `SchedulePreviewRequest` | 200, a list of `ScheduleDate` | 422 | E5.6 |
| `GET /me` | | 200, `Me` | | E5.2 |

Every other route of [7.1 to 7.3] moves under `/api` and is otherwise as it is.
`/auth/login`, `/auth/oidc/callback` and `/auth/logout` stay.

**FastAPI's own pages.** Everything outside `/api` and `/auth` belongs to the
front end [7], so none of these four may stay where it is. The two that move need
no session, as now.

| Today | From E5.1 |
| --- | --- |
| `/openapi.json` | `/api/openapi.json` |
| `/docs` | `/api/docs` |
| `/docs/oauth2-redirect` | Turned off. calcify has no OAuth2 scheme for the docs page to use |
| `/redoc` | Turned off. It shows the same schema as `/api/docs` |

### 1.3 Wire shapes

| Shape | Fields |
| --- | --- |
| `Task` | Gains `state` (`"in-progress"`, `"blocked"` or `null`), `blocked_reason` (text or `null`) and `one_time`. For a finished task `state` and `blocked_reason` are `null`, whatever the model holds [6.10] |
| `SkipResult` | A `WriteResult` for the cancelled task, and `next`: the `Task` that follows it, or `null` if nothing does. A repeated skip gives the instance that is there |
| `FinishedTask` | A `Task`, and `finished_at`: a time (1.5) |
| `Me` | `id`, `name`, `admin: bool` |
| `Snapshot` | Gains `timezone`, an IANA name such as `America/Los_Angeles` |
| `DueRule` | `{"kind": "same_day"}`, `{"kind": "window", "length": "P7D"}` or `{"kind": "no_deadline"}` |
| `CalendarSchedule` | `starts` may be `null` or left out. Gains `weekend`: `"keep"` (the default), `"before"` or `"after"` |
| `AfterCompletionSchedule` | `interval` also takes whole months, such as `"P3M"`, on their own and not mixed with days |
| `SchedulePreviewRequest` | `schedule`, `due_rule`, `day` (the date to count from) |
| `ScheduleDate` | `schedule_date`: a day. `due`: a day, a time or `null` |

- A template's `assignee` is the `AssigneeRule` that Create actions have today.
  Left out of a `TemplateCreate` it is nobody. `due_rule` left out is
  `same_day`, also for a chore with no schedule, which is then due the day it is
  made [5.4].
- `null` is refused for `assignee`, `due_rule` and `change_open_instances` in a
  `TemplatePatch`.
- In an `InstanceCreate`, `null` still means the same as leaving the field out.

### 1.4 Task states (E5.3)

| Patch | Does |
| --- | --- |
| `{"state": "in-progress"}` | Start |
| `{"state": "blocked", "blocked_reason": "..."}` | Block. The reason is optional |
| `{"blocked_reason": "..."}` or `null`, on a blocked task | Changes or removes the reason |
| `{"state": null}` | Unblock, or back to to do [6.10] |

- Any state can follow any other. Leaving blocked always removes the reason.
- A reason is one line: no line break or other control character, and not only
  whitespace. Otherwise 422.
- **Only the first `COMMENT` is the reason.** Other `COMMENT` lines stay as they
  are. A task that is not blocked keeps its `COMMENT`. Blocking it without a
  reason writes no `COMMENT`, so one that another client left then shows as the
  reason.
- An unknown value of `X-CALCIFY-STATE` reads as to do and is left in place
  until calcify sets a state.
- Completing, skipping and reopening write neither property, so a reopened task
  is in the state it was in [6.7].

**Undoing a skip [6.4].**

- The task is reopened first, and then the instance the skip made is deleted,
  with the ETag calcify wrote. In the other order, a refused reopen would leave
  the chore stopped.
- The un-completing rule applies as it is: a next instance that somebody
  changed, completed or skipped stays. calcify's own Updates and template edits
  do not count as a change. After a restart no ETag is held, so it stays.
- The api skips and the reactor keeps the ETags of what it writes, and the api
  may not call the reactor [8]. So the kept ETags have to live where both can
  use them, handed over by `calcify.app`. E5.3's plan says where.
- A task that another client cancelled can be reopened the same way. calcify
  can't tell the two apart, and has nothing to delete.

### 1.5 Chores own their turns and history (E5.4)

**Whose turn.** Every new instance gets its assignee from its own template's
rule: from a Create action, a skip, Start and "Do one now" alike [6.3]. An
`assignee` in the body of `POST .../instances` still wins.

- A rotation gives the member after the assignee of the template's **newest
  instance**, open or finished, one-time instances left out. With no instance,
  or one whose assignee is not in the rotation, it is the first member. Members
  who are gone are skipped, as now.
- **Newest** is by `CREATED`, the native property, which calcify writes on every
  task it creates from E5.4 on. An instance without it counts as older than any
  that has it.
- **Ties.** `CREATED` has whole seconds, so a chain worked through the API can
  have several instances with the same one. Instances without `CREATED` tie with
  each other, so a chain made before the upgrade is ordered by the same rules.
  Among those that tie for newest, in this order:
  1. One that another of them follows along `X-CALCIFY-PREV`, directly or
     through other instances, is not the newest.
  2. Of the rest, the instance just completed or skipped is the newest.
  3. If it is not among the rest, or nothing was just finished, as when a member
     presses Start, it is the one with the greatest UID, then list id. That is
     arbitrary, but never depends on the order of the local copy.
- Another client can write any `X-CALCIFY-PREV`, so following it has to end on a
  loop.

**The migration.** A stored template's rule is that of its own action that
creates itself, else that of the first other template's action that creates it,
by template id, else nobody. Afterwards no stored action has an assignee.

**One-time instances [6.7].**

- Completing one runs no actions, also when it is found completed on start.
  Skipping one creates nothing, so `next` is `null`.
- Its schedule date is the day it is made, not the next point of the schedule.
- Un-completing one deletes nothing, because nothing was made.

**Finished tasks.** `GET /tasks/finished` reads only the local copy, and gives
every completed or cancelled task in the managed lists whose `finished_at` is
`since` or later.

- `finished_at` is `COMPLETED` for a completed task that has it. Otherwise it is
  `LAST-MODIFIED`, and without that `DTSTAMP`, which every `VTODO` must have.
  calcify never changes a finished instance [5.5], so for a skipped task that is
  the time of the skip, unless another client edited it since.
- A task with none of the three readable is left out.
- `template` with an id that names no template gives the tasks that carry the
  id, so the history of a deleted chore can still be read.

### 1.6 Deadlines and schedules (E5.5)

**The due date** is the schedule date with the template's due rule applied. A
window counts calendar days. The schedule's `time`, or the time an interval in
hours gives, is then the time of day on the due date. With no deadline there is
no `DUE`, and so no alarm. A Create with an `offset` ignores the due rule.

**The next point** [5.4] is the first one after both the day of completion, or
of the skip, and the previous instance's due date less the window. The window is
the template's as it now is. With no previous due date, only the day counts.
This is the rule for making an instance. What an edit writes on one that is
already open is in 1.7.

- **Short months.** The 29th to the 31st, whether `BYMONTHDAY` or the first date
  says so, falls back to the month's last day. The same holds for 29 February
  in a yearly pattern (`calcify-1pp`).
- **Weekend rule.** It moves each point, and "after" in the rule above compares
  the moved days. So a chore moved from Saturday to Friday and done that Friday
  does not come back on Saturday.
- **Months** in an interval count calendar months from the day of completion,
  with the same fall-back: 31 January and one month is 28 February.

**First date [5.4].** `starts` may be left out. The chore's first ordinary
instance then sets it, whoever makes it, and every later point counts from it.

- **It is the pattern's own day**, before the weekend rule and the due rule. A
  moved day would shift the pattern. Every 4 weeks on Saturday, started for
  Saturday 2035-01-06 and moved to Monday the 8th, would come back on the 13th
  instead of 2035-02-03.
- **It is never read from a `DUE`.** A due date, less the window, only says which
  day the next point has to come after. So postponing a task can pass over a
  point, but never moves the pattern [6.4].
- **Start** sets it to the first day from today that the pattern allows, its
  `INTERVAL` aside, and that the weekend rule does not move to before today. The
  instance it makes is for that day. A `due` in the body changes only the
  instance.
- **A Create or a skip**, of this chore or another, sets it to the first day that
  the pattern allows, its `INTERVAL` aside, from the day of the completion or
  skip on, that day included. The instance is then for the next point by the
  rule above, counted from that date. So every 4 weeks without a weekday,
  created by another chore done on a Monday, comes 4 weeks after that Monday.
- **A Create with an `offset`** sets it in the same way, though its own due date
  ignores it. **"Do one now"** sets nothing.
- It is set only if it is still `null` and the pattern is unchanged, in one step
  with that check, so two makers can't both set it. A Create or a skip saves it
  before it writes the instance, so a retry gives the same point. Start saves it
  after the instance, so a Start that fails leaves nothing behind.
- Setting it is a change of the template, so both it and the instance are
  announced. It does not reach open instances, also while templates still have
  the setting that E5.6 removes.
- A later Start keeps the date. To count afresh, a member sets `starts` to
  `null` or to another day.
- The reactor only reads the database today. E5.5's plan gives it a way to set
  the date that also announces the change, handed over by `calcify.app`.

**Stored templates** get `no_deadline` if they have no schedule, which today
means no due date, and `same_day` otherwise. Their due dates do not change.

**Postpone keeps the time of day [6.4]** (`calcify-bfd`). A day given for a task
that is due at a time means that day at the same clock time on the household's
calendar. A time given is used as it is. The start still moves along by the same
number of days, as in phase 4 (section 4).

### 1.7 Editing a live chore (E5.6)

- `change_open_instances` is part of the edit and is stored nowhere. A `PATCH`
  without it is 422.
- If it is true, each open instance gets what the edit changed, and nothing else
  [6.6]. calcify compares the template before and after the edit field by field:

  | Changed on the template | Written on the open instance |
  | --- | --- |
  | Title, notes, priority, tags or alarm | That field alone |
  | Schedule or due rule | The due date, worked out as below |
  | Assignee rule | The assignee |

- **The alarm** has one exception, because it is relative to the due date. When
  the edit gives an instance its first due date, it also gets the template's
  alarm. When the edit takes the due date away, the alarm goes too. A due date
  that only moves leaves the alarm alone.
- What the edit did not change is left, also where another client changed it. So
  renaming a chore keeps the notes that somebody typed on the open task. Today's
  code copies all five fields if any of them changed, and E5.6 replaces that.
- If it is false, or the edit changes only the list or the actions, no instance
  is written.
- A retried write writes the same fields, with the template's values as they then
  are. The due date has a stricter rule below.
- If the edit leaves `starts` `null` and has to work out a schedule date afresh,
  it sets the first date as Start or a Create would (1.6), once for all open
  instances.
- E5.6's plan says what an edit does to a one-time instance and, for a rotation,
  to several open instances.

**The due date of an open instance.** The edit first finds the instance's
schedule date, then applies the new due rule to it. "Old" and "new" are the
template before and after this edit, which `TemplateUpdated` holds.

| The edit changed | The instance's schedule date |
| --- | --- |
| Only the due rule | The one it has: its due date less the old window [5.4]. Its time of day stays |
| Only the due rule, which was `no_deadline`, or the instance has no due date | Worked out afresh, as there is no date to work back from |
| The schedule, with or without the due rule | Worked out afresh, on the new schedule |

- So a new window never moves an open instance to another point. An instance for
  10 January that gets a week's window is due 17 January, also if the one before
  it was done early, or if it is already overdue.
- An instance due by the old rule `no_deadline` can still have a due date that
  somebody gave it. That is not a schedule date, so it is not used.
- **Worked out afresh** means the date the instance would have had if it had been
  made when it was, with the new schedule:
  - If it follows a completed or skipped instance, that is the next point (1.6)
    after that one's `finished_at` (1.5). The due date of that one counts only if
    it is of the same template, and **less the old window**, because it was made
    before this edit. If the old rule was `no_deadline` it does not count.
  - Otherwise it is what Start would give on the day of the instance's `CREATED`,
    or today without one.
- The new rule `no_deadline` takes the due date away.
- **The schedule date is worked out once for each edit and instance, not on each
  try.** A try that reached the server but failed to answer would otherwise move
  the date twice. If an earlier edit's write of the due date still waits to be
  tried again, the later edit takes the schedule date from that write instead of
  from the due date the instance still has, and replaces that write.

**Preview.** `POST /schedules/preview` gives the next 5 dates, or fewer if the
pattern ends. It starts with the date a chore started on `day` would get.

- An after-completion schedule goes on as if each instance were done on its
  schedule date. No schedule gives one date, `day` itself.
- It uses the functions that make instances, so the two can't disagree. It saves
  nothing and sends no event.

### 1.8 Hosting and events (E5.2)

**Front end.** The built front end is the folder `src/calcify/web/`, part of the
package, so there is nothing to configure. The web client's build will replace
its contents. Until then E5.2 puts two small static pages there: `index.html`
and `sign-in-failed.html`.

- `GET` of one of its files gives the file. Any other path outside `/api` and
  `/auth` gives the index page with 200 [7.4]. Neither needs a session.
- An unknown path under `/api` or `/auth` is 404 with JSON, never the index
  page.
- **A failed sign-in** is a 302 to `/sign-in-failed.html`, which says so in
  plain words and links to `/auth/login` (`calcify-g9w`). That covers every way
  it can fail: a provider that can't be used at `/auth/login`, a refusal, a bad
  callback and a database fault. What the cookies do stays as it is. The page is
  a file of its own, so that it works without the client's code, and the web
  client's build must keep it.

**Managed lists [3.2].** `only_lists` in `[caldav]` names the lists to manage. An
empty one is an error, and so is giving both it and `exclude_lists`. A name that
is no list on the account is logged and waited for, as for `exclude_lists`.

**Events.** No new event. Changed data is in 1.3.

| Call | Sends |
| --- | --- |
| A change of state | `task.upserted` |
| Unskip | `task.upserted` for the task, then `task.removed`, reason `deleted`, for the next instance if it goes |
| Do one now | `task.upserted`, with `one_time` true |
| Start, a Create or a skip that sets a chore's first date | `template.upserted` as well as the events for the tasks, in no promised order |
| Template edit | `template.upserted`, and one `task.upserted` for each open instance it changes, in no promised order |

### 1.9 The contract stories

Two stories under `calcify-dtz.1`, S2 stacked on S1:

- **S1** moves every API route under `/api`, and moves or turns off FastAPI's own
  pages (1.2). Those are not in the OpenAPI schema, so its test reads the app's
  routes too, and asks for the four old addresses. Every test, phase test and
  helper follows, and so does `README.md`. Nothing else changes: `/` keeps its
  greeting until E5.2. This is E5.2's first bullet in the breakdown. It comes
  first because it touches almost every API test, so lanes that run side by side
  would otherwise collide on it, and because the phase test uses the same helpers
  as the earlier ones.
- **S2** adds the types marked E5.1 in 1.1, the three new fields of the wire
  `Task`, the shapes of the three new routes, and those routes as stubs that
  need a session and raise `NotImplementedError`. The codec does not read or
  write the new properties yet. Phase test 1 compares whole tasks, so it gets the
  three new fields in what it expects. Nothing else in `phase_tests` changes.

## 2. Phase test

`phase_tests/test_phase_5.py`, in the `phase_tests` suite. Run it with:

```bash
uv run pytest phase_tests/test_phase_5.py --runxfail
```

CI also runs it on Stalwart, with `--caldav-server=stalwart`. It starts the
CalDAV server, the identity provider and calcify, and drives calcify only over
HTTP. It never imports `calcify`. Direct CalDAV requests read what the server
holds. The rules of the earlier phase tests hold: an `AssertionError` only for
what calcify did, and nothing that only one server does.

There are five tests, one for each epic after the contract, so that each epic
finishes one and none waits for the last. They share their set-up: the lists
`home` and `kitchen`, A (`dana`, the admin) and B (`sam`), each with an open
`/api/events` stream, the timezone `America/Los_Angeles` and a poll every 15
seconds. "Both" means both streams. What follows an API call arrives within 5
seconds of the response, and is the next event on both. So an event that should
not have been sent fails the step after it. A test never sleeps to show that
nothing happened: it makes a one-off task, whose event must be the next, and
ends by reading what the server holds.

Each test uses only what its epic and the ones before it build. It never sends a
field that a later epic adds, because that is 422 until then (section 1), nor one
that a later epic takes away (`settings`, or an `assignee` on an action). Its
steps and checks never depend on a default that a later epic changes. So every
chore in 2.2 and 2.3 has a calendar schedule with a first date: one without a
schedule has no due date until E5.5 and is due the day it is made from then on.

### 2.1 `test_hosting` (E5.2)

1. `GET /` is 200 and HTML. A made-up path such as `/chores/some-id` gives the
   same page. `/api/no-such-call` is 404 and not HTML.
2. Without a session, every call of design 7.1 to 7.3 answers 401 at its `/api`
   path. That shows that it is there. `/events`, without the prefix, gives the
   index page.
3. `GET /auth/oidc/callback` with no sign-in under way is a 302 to a page that
   is 200 and HTML.
4. A and B sign in. `/api/me` has `admin` true for A and false for B. The
   snapshot has the timezone.

### 2.2 `test_task_states` (E5.3)

1. A makes a one-off task and starts it. Both get it with `state` in-progress.
   On the server it has `X-CALCIFY-STATE:in-progress`, and its `STATUS` is not
   `IN-PROCESS`.
2. B blocks it with the reason "Waiting for a part, due Friday". Both get the
   state and the reason, comma included. The server has one `COMMENT`.
3. A completes it and reopens it. Both get it back, still blocked, with its
   reason.
4. B unblocks it. Both get `state` and `blocked_reason` `null`. The server has
   neither property.
5. A makes a chore due every Tuesday from 2035-01-02, starts it (T1) and skips
   it. The answer's `next` is T2, due 2035-01-09. Both get T2, then
   `task.removed` for T1, reason `skipped`.
6. B takes the skip back with the ETag from step 5. Both get T1, open and due
   2035-01-02, then `task.removed` for T2, reason `deleted`. A second `unskip`
   with T1's new ETag is 409.
7. The server holds the one-off task and T1, both open, and nothing else.

### 2.3 `test_chore_turns_and_history` (E5.4)

1. A makes a chore due every Tuesday from 2035-01-02, with the rotation A, B on
   the template, and an action that creates itself. Started with an empty body,
   T1 goes to A. Completed, T2 goes to B. No step here checks a due date.
2. A deletes T2, so the chore is stopped.
3. B posts `{"one_time": true}`. Both get O1, with `one_time` true, assigned to
   B. The server has `X-CALCIFY-ONE-TIME:yes`.
4. O1 is completed. Both get only `task.removed`. A then makes a one-off task,
   whose event is the next, and completes it.
5. A starts the chore. T3 goes to B: O1 did not use up B's turn. Skipped, T4
   goes to A.
6. `GET /api/tasks/finished` since the test began gives T1, O1, the one-off task
   and T3, with their statuses, and `finished_at` never rises down the list.
   With `template` it gives the same without the one-off task. Since an hour
   from now it is empty. Without `since` it is 422.
7. The server holds those four and T4, and nothing else.

### 2.4 `test_deadlines_and_schedules` (E5.5)

1. A chore on the 10th, from 2035-01-01, with a window of `P7D`. Started, it is
   due 2035-01-17. Completed, the next is due 2035-02-17.
2. A chore on the 31st, due the same day. The due dates are 2035-01-31, then
   2035-02-28, then 2035-03-31.
3. A chore every 4 days after completion with no deadline. Its instance has no
   due date, and no `DUE` on the server.
4. A one-off task due 2035-01-10 at 09:00 is postponed to the day 2035-01-15.
   Both get it due 2035-01-15 at 09:00 in the household's timezone.

### 2.5 `test_editing_a_live_chore` (E5.6)

1. A makes a chore on the 10th, from 2035-01-01, due the same day, for A. T1 is
   due 2035-01-10.
2. A renames the chore with `change_open_instances` false. Both get only
   `template.upserted`, and then a one-off task that A makes. T1 has its old
   title on the server.
3. A gives the chore a window of `P7D` and makes it B's, with
   `change_open_instances` true. Both get `template.upserted`, and T1 due
   2035-01-17, assigned to B, still with its old title.
4. A `PATCH` without `change_open_instances` is 422.
5. A preview from 2035-01-01 of the 31st of each month, with the weekend rule
   `before` and a window of `P7D`. It gives the schedule dates 2035-01-31,
   02-28, 03-30, 04-30 and 05-31, and the due dates 2035-02-07, 03-07, 04-06,
   05-07 and 06-07. 31 March is a Saturday.
6. The server holds T1 and the one-off task, and nothing else.

### 2.6 Failing until the phase is done

Each test has its own `xfail(strict=True, raises=AssertionError)` marker. **The
story that makes a test pass removes its marker.** That is the same agreed
exception to lane ownership as in earlier phases.

**The story** (unit `phase-test`, one story, full track, parent `calcify-dtz`)
also:

- lets the helper that reads `/api/me` accept a field beside `id` and `name`,
  because E5.2 adds one;
- adds to `tests/test_caldav_premises.py` what the tests rest on and a marker
  would hide. A task with `X-CALCIFY-STATE`, `X-CALCIFY-ONE-TIME`, a `COMMENT`
  with an escaped comma, `CREATED` and `LAST-MODIFIED` is read back with all
  five values as written, also after a direct write that completes it.

## 3. Epics, lanes and order

| Unit | Lane | Waits on | Why |
| --- | --- | --- | --- |
| E5.1 Phase contract (`calcify-dtz.1`) | Domain | Nothing | Every lane builds on its paths, types and shapes |
| Phase test (`phase-test`) | Ops | E5.1 | Uses the helpers that S1 moves to `/api`, and is written before the code it tests |
| E5.2 Hosting the web app (`calcify-dtz.2`) | Server | E5.1, phase test | Removes a marker. Needs nothing from the chores |
| E5.3 Task states (`calcify-dtz.3`) | Domain | E5.1, phase test | Removes a marker. First in its lane after the contract, because the client's first screen needs it |
| E5.4 Chores own their turns and history (`calcify-dtz.4`) | Domain | E5.1, phase test, E5.3 | Next in its lane. Both edit the codec and skip. First of the three that change the stored template |
| E5.5 Deadlines and schedules (`calcify-dtz.5`) | Domain | E5.1, phase test, E5.4 | Next in its lane. Changes the stored template and the making of instances that E5.4 leaves behind |
| E5.6 Editing a live chore (`calcify-dtz.6`) | Server | E5.1, phase test, E5.2, E5.5 | Next in its lane after E5.2. Carries E5.4's assignee rule and E5.5's due rule to open instances, and previews E5.5's dates |

Run order: the contract; the phase test; then E5.2 beside E5.3, E5.4 and E5.5 in
that order; then E5.6.

Notes that bind the epic plans:

- **Lanes.** The breakdown gives several epics to more than one lane, so these
  are agreed exceptions. E5.2 adds `only_lists` to `calcify.model.config` and
  its filter to `calcify.store`. E5.3 and E5.4 edit `calcify.codec`, `api` and,
  for E5.4, `db`. E5.5 edits `api`, `db` and `app.py`. E5.6 edits `calcify.model` and
  `calcify.reactor`.
- **E5.2 beside the Domain lane.** Both edit `api/schemas.py`, `api/wire.py` and
  `app.py`, in different places. E5.2 leaves the routes of tasks and templates
  alone.
- **Stored templates.** E5.4, E5.5 and E5.6 each change the stored shape, and
  each brings a step in `MIGRATIONS` with a test that opens a database of the
  release before, with templates in it. A step once merged is never changed.
- **Earlier phase tests** keep their steps and follow the new shapes. Each epic
  changes what it breaks, in the same pull request:

  | Epic | Changes |
  | --- | --- |
  | E5.1 | S1: the paths, everywhere. S2: `state`, `blocked_reason` and `one_time` in the tasks that phase 1 expects |
  | E5.2 | `timezone` in the snapshot that phase 1 expects, and `admin` in its `/api/me`. Phase 1 uses that answer as the snapshot's member too, where `admin` is not sent |
  | E5.3 | The answer to a skip in phase 4 |
  | E5.4 | The assignee rules in phases 3 and 4 |
  | E5.5 | `due_rule: no_deadline` for the chores without a schedule in phase 3 |
  | E5.6 | `settings` and the edits in phase 3 |

- **E5.4** must not change the derived UIDs of phases 3 and 4. Its plan needs
  these unit tests of the rotation, with every instance given the same
  `CREATED`, and again with none:
  - T1 (A) was completed and made T2 (B). Completing T2 gives A, whatever order
    the local copy has them in.
  - T1 (A) was completed, and T3 (B) was started by hand, so nothing links them.
    Skipping T3 gives A, in either order.
  - A loop in `X-CALCIFY-PREV` ends.
- **E5.5** needs tests of these, apart from what 1.6 lists:
  - `FREQ=WEEKLY;INTERVAL=4;BYDAY=SA`, weekend rule `after`, no first date,
    started on 2035-01-02. The instance is for Monday 2035-01-08, `starts` is
    2035-01-06, and the next is for Monday 2035-02-05 (the point 2035-02-03).
  - `FREQ=MONTHLY;INTERVAL=3;BYMONTHDAY=1`, weekend rule `before`, no first date,
    started on 2035-08-15. The instance is for Friday 2035-08-31, `starts` is
    2035-09-01, and the next is for Friday 2035-11-30 (the point 2035-12-01).
  - `FREQ=MONTHLY` alone, weekend rule `after`, started on Saturday 2035-09-15.
    The next is for Monday 2035-10-15, so the day stays the 15th.
  - The first chore again, its first instance made by another chore's action on
    2035-01-02, postponed from 2035-01-08 to the 15th and completed that day. The
    next is for the point 2035-02-03, and the one after for 2035-03-03. The same
    after a restart between saving the date and writing the instance.
- **E5.6** needs tests, against the CalDAV server, of an edit that changes only
  the title with `change_open_instances` true. Notes, tags, priority, alarm, due
  date and assignee that a direct CalDAV write changed stay as written. It also
  needs one for each other row of the first table in 1.7, and for a due date that
  appears and one that goes.
- **E5.6** also needs these tests of the due date, each of a chore on the 10th
  from 2035-01-01, due the same day unless it says otherwise, and edited with
  `change_open_instances` true:
  - T1, due 2035-01-10, was completed on 2035-01-08, so T2 is due 2035-02-10. The
    edit adds a window of `P7D`. T2 becomes due 2035-02-17, not 2035-01-17.
  - T1 was made by Start on 2035-01-02, is due 2035-01-10 and still open on
    2035-01-12. The edit adds `P7D`. T1 becomes due 2035-01-17, not 2035-02-17.
  - As the first, but the edit moves the chore to the 9th and adds `P7D`. T2
    becomes due 2035-02-16, for 2035-02-09. Less the new window it would repeat
    January.
  - The rule was `no_deadline`, T1 was made by Start on 2035-01-02, and the edit
    on 2035-01-12 makes it `same_day`. T1 becomes due 2035-01-10. With T1
    completed on 2035-01-08 instead, T2 becomes due 2035-01-10.
  - The write that adds `P7D` reaches the server, but its answer is lost. The
    retry leaves the date at 2035-01-17.
  - An edit to `P7D` still waits to be tried again when a second one makes the
    window `P14D`. T1 ends up due 2035-01-24.
- **Bugs.** E5.2 closes `calcify-g9w`, E5.4 `calcify-ec8`, and E5.5
  `calcify-1pp` and `calcify-bfd`.

## 4. Choices the design leaves open

None changes a sentence of the design.

- **Full track everywhere.** The workflow would put the contract on the light
  track. Dan asked for only the full loop in this phase.
- **`CREATED` and `LAST-MODIFIED`.** "The newest instance" [6.3] and "skipped
  tasks, newest first" [7.3] need two times that no field in 4.1 holds. Both
  have a native iCalendar field, so calcify uses those [tenet 3].
- **The start of a postponed task.** `calcify-bfd` also says that the start
  should move only if it would land after the new due date. This plan keeps the
  rule of phase 4 (1.3), where the start moves along. Reminders writes the start
  and the due date at the same moment [10.2], and moving both keeps them
  together. The design says nothing about the start. The bug it reports, the
  lost time of day, is fixed either way.
- **When "Do one now" is due.** Its schedule date is the day it is made, because
  the name says now. A member can send another `due`.
- **A chore first made by another chore** gets its first date then (1.6). Design
  5.4 says that starting the chore sets it, and this plan reads the first
  ordinary instance as the start, whoever makes it. Otherwise the pattern would
  have nothing to count from except a due date, which people move.
- **Restarting an every-4-weeks chore** keeps its first date (1.6). Setting it
  again would silently move a pattern that a member chose.
- **Blocking a task that has somebody's `COMMENT`** shows that comment as the
  reason (1.4). Removing it would lose another client's data [tenet 2].
- **`change_open_instances` is required**, because each edit has to say [6.6]. A
  default would hide the choice.
- **A skip edited elsewhere.** If another client edits a skipped task, its
  `finished_at` becomes the time of that edit (1.5). Nothing better is recorded.
- **Accepted limit: the window an instance was made with is not recorded.**
  Design 5.4 stores no schedule date and subtracts the template's window, so an
  instance that an edit of the window did not reach is off by the difference.
  - A chore on the 10th, due the same day, has T1 due 10 January. The window
    becomes a week with `change_open_instances` false. T1 done on 5 January gives
    the later of 5 and 3 January, so the next is for 10 January again. Done on
    the 10th or later, it is right.
  - A narrower window can pass over a point in the same way.
  - A later edit with `change_open_instances` true works back with the same wrong
    window.
  - An instance that a Create with an `offset` made has no schedule date either.
    An edit treats its due date like any other.

  A member avoids the first three by letting the edit change the open task too.

## 5. Refute findings and how each was handled

All were accepted. None changes the design.

### Second round

| Finding | Handled |
| --- | --- |
| Adding a due window to a live chore can move its open task to the wrong month | Fixed in 1.7, which now says how the due date of an open instance is worked out. If only the due rule changed, the instance keeps its schedule date, its due date less the old window. From `no_deadline`, or with a changed schedule, the date is worked out afresh, and the predecessor's due date is taken less the old window. Since the new date now builds on the old one, 1.7 also says that a retry or a second edit must not move it twice. Section 3 requires tests of both cases of the finding and of these. The effect with `change_open_instances` false is an accepted limit in section 4 |
| Phase tests are told to send fields that are still refused when their epic must pass them | Fixed in section 2. A test never sends a field of a later epic and never depends on a default that one changes. The chore in 2.3 now has a calendar schedule, and no due date is checked there. The phase-test story has a criterion for this |
| The list of earlier phase tests to update misses the contract and E5.2 | Fixed in section 3, which now lists every epic, with `/api/me` in phase 1 as well. S2 says what changes in `phase_tests` (1.9) and has a criterion for it |

### First round

| Finding | Handled |
| --- | --- |
| Storing the weekend-moved date as `starts` shifts the pattern, and a chore first made by another chore counts from a due date that people move | Fixed in 1.6. `starts` is the pattern's own day, before the weekend and due rules. The first ordinary instance sets it, whoever makes it, and no anchor is ever read from a `DUE`. Section 3 requires tests of both cases of the finding, of a pattern that takes its day from the first date, and of a postponed task. Section 4 says how this reads the design |
| An edit rewrites fields it did not change, against design 6.6 | Fixed in 1.7. Fields are compared and written one by one. The alarm also follows when the due date appears or goes. Section 3 requires a test that an edit of the title alone keeps what a direct CalDAV write changed |
| "Newest by `CREATED`" has no rule for a tie within one second | Fixed in 1.5. Ties go by the chain, then to the instance just completed or skipped, then by UID, so the order of the local copy never counts. The same rules now order instances without `CREATED`, which was left to E5.4's plan. Section 3 requires tests with equal `CREATED`. Test 2.3 no longer depends on the second |
| S1 leaves `/redoc` and `/docs/oauth2-redirect` outside `/api`, and no criterion catches it | Fixed in 1.2, which turns both off and says that `/api/docs` and `/api/openapi.json` need no session. S1's criteria now ask for all four old addresses and check the app's routes, not only the schema (1.9) |
