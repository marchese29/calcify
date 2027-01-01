# E5.6 Editing a live chore: epic plan

Epic: `calcify-dtz.6` (lane Server). Date: 2027-01-01. First version.

After this epic each template edit says whether it also changes the open
instances, and if so it changes what the edit touched and nothing else [6.6]. The
template's own setting goes away. `POST /schedules/preview` shows the dates a
schedule would give [6.6, 7.3]. Numbers in brackets are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
and the [phase plan](README.md), whose 1.1 to 1.3, 1.7 and 1.8 are the contract.
The files in `docs/decisions/phase-5/` bind it too. It is planned against `main`
at `306beb4`, which has all of E5.5.

## 1. Stories

Each is stacked on the one before it. All are on the full track, as Dan asked
for this phase, and each holds rules worth arguing about.

| Key | Story | Track |
| --- | --- | --- |
| S1 | Preview the dates a schedule would give | full |
| S2 | Write only the fields a template edit changed | full |
| S3 | Work out an open instance's new due date once for each edit | full |
| S4 | Carry a new due rule or schedule to open instances | full |
| S5 | Carry a new assignee rule to open instances | full |
| S6 | Let each template edit say whether it reaches open instances | full |

**Why the request field comes last.** S2 to S5 make a rewrite right while the
template's setting still decides whether there is one. So `main` never accepts
`change_open_instances` and then does only part of what it promises (phase plan,
section 1). Until S6 a body that names it is 422.

**Files.** Anything else a story needs is a finding for triage.

- S1: `src/calcify/model/schedules.py`; in `src/calcify/api/`, `schedules.py`,
  `schemas.py` and `template_bodies.py`; `tests/test_schedules.py`,
  `tests/test_api_schemas.py`, a new `tests/test_api_schedules.py`; `README.md`.
- S2: `src/calcify/model/instances.py`, `src/calcify/reactor/actions.py`;
  `tests/reactor/test_template_edits.py`, `tests/test_instances.py`, a new
  `tests/test_template_edits_caldav.py`.
- S3: in `src/calcify/reactor/`, `actions.py`, `reactor.py` and `steps.py`; in
  `tests/reactor/`, `helpers.py`, `test_template_edits.py`,
  `test_applying_edits.py`, `test_steps.py` and `test_step_waits.py`.
- S4: in `src/calcify/model/`, `schedules.py`, `instances.py`, `first_dates.py`,
  `turns.py` and `changes.py`; `src/calcify/api/template_catalog.py`;
  `src/calcify/app.py`; `src/calcify/reactor/actions.py`; the tests of these,
  `tests/reactor/helpers.py`, `tests/reactor/test_applying_edits.py`,
  `tests/test_template_edits_caldav.py`, `tests/test_chores.py`, and every test
  that builds a `TemplateUpdated`.
- S5: in `src/calcify/model/`, `assignment.py` and `turns.py`;
  `src/calcify/reactor/actions.py`; `tests/test_assignment.py`,
  `tests/test_turns.py`, `tests/reactor/test_template_edits.py`,
  `tests/reactor/test_applying_edits.py`, `tests/test_template_edits_caldav.py`.
- S6: in `src/calcify/model/`, `templates.py` and `changes.py`; in
  `src/calcify/api/`, `schemas.py`, `template_bodies.py`, `template_catalog.py`,
  `templates.py` and `wire.py`; `src/calcify/db/schema.py` and
  `template_encoding.py`; `src/calcify/reactor/actions.py`; every test and helper
  that builds a `Template` or a `TemplateUpdated`, names `settings` or edits a
  template; in `phase_tests/`, `test_phase_3.py` and the marker of
  `test_editing_a_live_chore` in `test_phase_5.py`; `README.md`.

`calcify.model` and `calcify.reactor` are the exceptions the phase plan agrees
for this epic (section 3). `api`, `db` and `app.py` are the lane's own. Nothing
touches `calcify.state`, `calcify.store`, `calcify.codec` or `web/`.

## 2. How it is built

### 2.1 Preview (S1)

A pure function in `calcify.model.schedules` gives the occurrences. It calls
`started`, `first_occurrence` and `next_occurrence`, and holds no date rule of its
own.

- **The first date is filled in once, with `started`,** before anything else. If
  each step filled it in again, an every-4-weeks pattern would count from a new
  date each time.
- Each further date is that of an instance finished **at the moment the one before
  it was for**: its schedule date, at the schedule's time or, where an interval in
  hours gives a time, at that time. A schedule date without a time counts from the
  start of that day. That moment does not depend on the due rule, so with
  `no_deadline` the schedule dates are the same as with `same_day`.
- No schedule gives one date. An `OverflowError`, or a pattern with no point left,
  ends the list.
- **`day` is a date in the years 1900 to 2199,** as `starts` is. Otherwise it is
  422. The cost of a search grows with its distance from `starts`.
- The route is a plain `def`, so FastAPI runs it in a thread: a daily pattern from
  1900 previewed in 2199 took 4 seconds on this machine, and must not stop the
  event loop.
- The functions that turn a schedule and a due rule from a body into model objects
  are in `template_bodies.py`. They become public, and are not copied.

### 2.2 Field by field (S2)

`rewrites` compares the template before and after for each of title, notes,
priority, tags and alarm, and a write carries the names of those that differ. Each
try reads the template and builds an `InstanceChanges` of those fields, with the
values the template then has, and applies it with the function that an Update
action uses. So there is one way to change fields on an open instance.

The alarm follows the contract (phase plan, 1.7):

| The write | The instance's alarm |
| --- | --- |
| Gives the instance a due date, and it had none | The template's |
| Takes its due date away | Goes |
| Moves its due date, or leaves it | Stays, unless the edit changed the alarm |
| The edit changed the alarm, and the instance has a due date | The template's |
| The edit changed the alarm, and the instance has none | Stays none |

`with_copied` is then only for new instances, and loses its `fields` parameter.

### 2.3 Once for each edit (S3)

**The due date is worked out when the reactor handles the edit, not when a write is
tried.** `Actions.rewrites` becomes `async`, because this is also where a first
date is saved. A write carries the finished due date, and a retry writes that same
date. So a try whose answer was lost can't move it twice.

**One rewrite waits for each instance at most.** The steps that wait are the only
record of it; `TaskActions` keeps none of its own, so nothing is left behind when a
step is given up or dropped.

- A `Write`, and its `Step`, can carry what it rewrites: the instance, the names
  of the fields, and the occurrence and due date if it sets one.
- The reactor hands `rewrites` those that wait. When an edit reaches an instance
  for which one waits, the new write takes its place. It carries the fields of both
  edits, and the earlier one's due date unless the new edit works out another. It
  starts with no failed tries.
- An edit that does not reach open instances, or changes nothing an instance has,
  leaves a waiting one alone.
- A waiting one belongs to the task it would now write, found by list and UID and
  else by UID alone, as `_held` does. So it is also found after the task moved to
  another list.

**What a later edit that does not reach open instances means for a waiting one.**
The other fields get the template's values as they are at the try, as the contract
says. The due date stays as it was worked out.

**A date that can't be worked out** (`OverflowError`, `UnwritableTask`, or no point
left) is logged by ids. That instance keeps its due date, still gets the edit's
other fields, and does not stop the other instances.

**The first date** of a schedule without one is saved here, with one call of
`set_first_date`, and not in a loop:

- The stored schedule is the edit's own, with or without a first date: all
  instances count from the date it then has.
- It is another one: a later edit is on its way. Nothing is saved, and the dates of
  this edit count from a first date worked out for them alone.
- The template is gone: no instance is written.

S3 keeps the date rules as they are: only an edit of the schedule gives a new date.

### 2.4 Which date (S4)

"Old" and "new" are the template before and after the edit.

| The edit changed | Ordinary instance | One-time instance |
| --- | --- | --- |
| Only the due rule | Its due date less the old window, then the new rule | The same |
| Only the due rule, and the old one was `no_deadline` or the instance has no due date | Worked out afresh | `one_time_occurrence` by the new template, on the day it was made |
| The schedule | Worked out afresh | Left |
| Both | Worked out afresh | As if only the due rule had changed |

- **Afresh, after a finished instance:** `next_occurrence` on the new schedule,
  finished at that one's `finished_at`. Its due date counts only if it is of the
  same template, less the **old** window, and not at all if the old rule was
  `no_deadline`. So `next_occurrence` is also told the rule that the previous due
  date was made by. Every other caller gives the template's own.
- **Afresh, otherwise:** `first_occurrence` on the new schedule, on the day of the
  instance's `created` in the household's timezone, or today without one. That also
  holds if the task before it is not held, is open again or has no `finished_at`.
- **Time of day.** Taking off one window and adding another keeps the clock time
  the due date has on the household's calendar, and its zone, as postponing does. A
  clock time that the schedule date skips is not lost on the way: the time is kept
  beside the schedule date, and is only put on the day the new rule gives.
- **From a write that waits.** If a rewrite with an occurrence waits for the
  instance and the edit changed only the due rule, the schedule date, and the time
  beside it, are those of that write. That holds also if its rule was
  `no_deadline`, so a write must keep the occurrence even where it has no due date.
- **`no_deadline`** takes the due date away. The schedule date is still worked out,
  and a first date still set, as Start does for such a chore.
- **The first date** is set by the oldest open ordinary instance, as Start or a
  Create would, for all. Oldest is by the order in `calcify.model.turns`, so the
  order of the local copy never counts. A one-time instance sets none.
- **The start (`DTSTART`)** is left as it is. Only if it can't stand beside the new
  due date does it become the due date, which is also what postponing falls back to.
  Today the codec refuses such a write and the whole edit is lost for that task.

**An instance made since the edit.** The reactor may handle an edit a while after
it was saved, for example behind a slow write. An instance made in between already
has the new window, and "less the old, plus the new" would add it twice. So:

- `TemplateUpdated` gains `at: datetime`, which `TemplateCatalog` takes under its
  lock before it stores the edit. The catalog gets its clock as a parameter, and
  `calcify.app` gives it the clock that the store writes `CREATED` with, which can
  be pinned.
- An instance whose `created` is `at` or later, in whole seconds, has its date
  worked out afresh, also when only the due rule changed. That gives the date it
  has if it was made by the new rule, and the right one if it was made by the old.

### 2.5 Whose turn (S5)

An edit that changed the assignee rule gives each open instance an assignee from
the new rule. `FixedAssignee` gives that member and `NoAssignee` nobody, one-time
instances included.

**A rotation** deals its turns out again:

1. The open ordinary instances are put in order, oldest first. The order is that of
   `newest_instance` with nothing just finished: the newest, then the newest of the
   rest, and so on, turned around.
2. The first goes to the member after the assignee of the newest **finished**
   ordinary instance, or to the first member if there is none. Each other one goes
   to the member after the one before it.
3. A one-time instance gets the member that "Do one now" would give once the
   ordinary ones are written. Two one-time instances get the same one, as they use
   up no turn.

Members who are gone are skipped, and a fixed member who is gone gives nobody, as
for a new instance. It is a pure function over the local copy, and each try asks it
again with the template as it then is. It reads no open instance's assignee, so a
try after a lost answer gives the same member, and it does not matter which of
several instances is written first.

### 2.6 The edit says (S6)

- `TemplatePatch.change_open_instances: bool` is required and has no default.
  `TemplateUpdated.change_open_instances` carries it. It is on no response and is
  stored nowhere.
- `settings` and `TemplateSettings` go from every body, and
  `Template.apply_edits_to_open_instances` goes from the model, the wire and the
  stored row.
- `rewrites` looks at the edit alone. A try no longer asks whether the template
  lets edits reach instances: the answer was given with the edit.
- The migration is one step at the end of `MIGRATIONS`:

  ```sql
  UPDATE templates SET definition = json_remove(definition, '$.apply_edits_to_open_instances');
  ```

## 3. The stories

2035-01-01 is a Monday. Dates are in the household's timezone,
America/Los_Angeles, unless it says otherwise. In S2 to S5 "an edit" is one of a
template whose setting lets edits reach open instances.

No test sleeps or relies on how long something takes. The in-memory store writes no
`created`, so a test that needs one puts the instance in the store with it.

### S1. Preview the dates a schedule would give

**As a pure function,** schedule date and due date:

1. The 31st of each month with `before` and a window of `P7D`, from 2035-01-01:
   the five pairs of phase test 2.5, step 5.
2. `FREQ=WEEKLY;INTERVAL=4;BYDAY=SA` with `after` and no first date, from
   2035-01-02: 2035-01-08, 02-05, 03-05, 04-02 and 04-30.
3. `P1M` after completion, from 2035-01-31: 01-31, 02-28, 03-28, 04-28 and 05-28.
4. `P4D` at 09:00 with a window of `P7D`, from 2035-03-03: the schedule dates 03-03,
   03-07, 03-11, 03-15 and 03-19, each due 7 days later at 09:00, across the clock
   change.
5. `PT4H`, `same_day`, from 2035-01-01: due that day, then that day at 04:00, 08:00,
   12:00 and 16:00. With `no_deadline` the schedule dates are the same and nothing
   is due.
6. For each kind of schedule, `no_deadline` gives the schedule dates of `same_day`.
7. No schedule gives one date: `day`, due by the rule.
8. The first date equals what `first_occurrence` gives for a start on `day`, also
   with `starts` in the future.
9. A date past the year 9999 ends the list: dates before it are given, and nothing
   is raised.

**The route**

10. The body of 1 is 200 with the five objects, in order. A due date at a time has
    an offset, and one that is missing is `null`.
11. 422 for: a pattern that `POST /api/templates` refuses, a window of `P0D`, a
    missing `schedule`, `due_rule` or `day`, an unknown field, and a `day` of
    1899-12-31 or 2200-01-01. 1900-01-01 and 2199-12-31 are taken. Without a session
    it is 401.
12. It stores no template and sends no event: a change made afterwards is the next
    event on an open stream.
13. The README names the call.

### S2. Write only the fields a template edit changed

1. For each of title, notes, priority, tags and alarm: an edit of that field alone
   writes it. The other four, the due date, the start and the assignee, all changed
   by another client, stay as they are.
2. An edit of two fields writes both, in one write. An edit that changes none of
   the five and not the schedule gives no write.
3. Each row of the table in 2.2, with an instance whose alarm another client
   changed. A due date that only moves keeps their alarm.
4. An edit that clears the notes, the tags or the alarm clears them.
5. A try writes the edit's fields with the template's values as they then are, and
   not a field that only a later edit changed.
6. An instance that has the value already is not written. Another client's change
   that the copy has not seen survives, if it is to another field.
7. A rewrite still does not count as a change by a person, so un-completing and
   unskip delete the instance as before.
8. **On the CalDAV test server,** with the API and a reactor: an instance's notes,
   tags, priority, alarm, due date and assignee are changed with a direct CalDAV
   write, and the template's title is edited. The object has the new `SUMMARY`, and
   all else, an unknown property included, is as written. One test for each other
   field shows that it arrives.

### S3. Work out an open instance's new due date once for each edit

1. An edit of the schedule whose write fails, and is tried again a day later by the
   clock, gives the date of the day the edit was handled.
2. The store takes the write and loses the answer. The retry leaves the due date,
   and writes nothing more.
3. An instance for which a rewrite waits is reached by a second edit:
   - the title, then the notes: one write waits afterwards, and it writes both;
   - the schedule, then the title: it writes the title and the date of the first
     edit;
   - the schedule twice: it writes the date of the second, and the first is never
     written afterwards.
4. The merged write has all its tries left. One that succeeds leaves no step
   waiting.
5. A second edit that does not reach open instances, and one of another template,
   leave the waiting write as it is. It then writes the due date that the first edit
   worked out.
6. The instance moved to another list while its write waits. A second edit merges
   with it all the same.
7. After a write was given up, the next edit starts from what the instance holds.
8. A template without a first date, two open instances: the first date is saved
   once, before any write, and both count from it. A failed write changes neither
   that date nor the instance's date at the next try.
9. A later edit has already replaced the schedule when the first is handled: the
   first saves no first date. With the template deleted it writes nothing and
   raises nothing.
10. The date of one of two instances can't be worked out: it keeps its due date and
    gets the new title, and the other gets both. The log has ids only.
11. A trigger and an un-completing still wait, retry and are dropped as before, and
    a waiting rewrite still does not hold back the checkpoint.

### S4. Carry a new due rule or schedule to open instances

The chore is on the 10th from 2035-01-01 and due the same day, unless it says
otherwise. The first six are the phase plan's (section 3).

1. T1, due 2035-01-10, was completed on 2035-01-08, so T2 is due 2035-02-10. Adding
   `P7D` makes T2 due 2035-02-17.
2. T1 was made by Start on 2035-01-02 and is open on 2035-01-12. Adding `P7D` makes
   it due 2035-01-17.
3. As 1, and the edit also moves the chore to the 9th. T2 is due 2035-02-16.
4. The rule was `no_deadline`, T1 was made on 2035-01-02, and the edit on 2035-01-12
   makes it `same_day`. T1 is due 2035-01-10. With T1 completed on 2035-01-08, T2 is
   due 2035-01-10.
5. The write that adds `P7D` reaches the server and its answer is lost. The retry
   leaves 2035-01-17.
6. That write still waits when a second edit makes the window `P14D`: T1 ends up due
   2035-01-24. The same if the first write did reach the server.
7. The first edit, which waits, made the rule `no_deadline`, and the second makes it
   `P7D`. T1 is due 2035-01-17.

**Each row of the table**

8. The edit moves the chore to the 20th. T1, made on 2035-01-02, is due 2035-01-20,
   whether the edit is on the 3rd or the 12th. Without a `created` it counts from
   today. The day of `created` is the household's.
9. The predecessor was skipped: the date counts from its `finished_at`, not from the
   edit. One of another template: its due date does not count. One that is open
   again or not held: as 8.
10. The instance has no due date though the old rule gives one: worked out afresh. It
    has one that somebody typed though the old rule was `no_deadline`: that date is
    not used.
11. The new rule `no_deadline` takes the due date and the alarm away, and the start
    stays. A due date that appears brings the template's alarm. One that moves
    leaves an alarm that another client set.
12. Narrowing `P14D` to `P2D` moves the due date back by 12 days.

**Time of day**

13. Due 2035-03-10 at 09:00, adding `P7D` gives 2035-03-17 at 09:00, and a due date
    another client wrote in `America/New_York` stays in that zone. An instance with
    the window `P7D` is due 2035-03-18 at 02:30. An edit to `P14D` waits to be
    written, and then one to `P8D` comes: it is due 2035-03-19 at 02:30, though the
    clocks skip 02:30 on its schedule date, the 11th.

**One-time instances**

14. An edit of the schedule alone leaves the due date of a one-time instance, also
    one that somebody postponed. Adding `P7D` moves it by 7 days. From `no_deadline`
    to `same_day` it is due the day it was made.
15. With only a one-time instance open, a schedule without a first date keeps
    `starts` `null`, and no `TemplateStarted` is told.

**First dates**

16. The template gets `FREQ=WEEKLY;INTERVAL=4;BYDAY=SA` without a first date, and
    two ordinary instances are open. The older sets the first date, in either order
    of the local copy, and both get their due date from it.
17. The same when only the due rule changed from `no_deadline` on a chore without a
    first date.

**Races and the start**

18. An edit that adds `P7D` is handled after an instance was made from the edited
    template, due 2035-01-17 and with a `created` in the second of the edit or later.
    It stays due 2035-01-17. One made just before, and due 2035-01-10, becomes due
    the 17th.
19. `TemplateUpdated.at` is the catalog's clock, read before the template is stored.
    With today pinned, the app's catalog and store give the same time.
20. A start before the new due date stays. A new due date before the start, or a day
    where the start is a time, makes the start the due date, and the edit's other
    fields are written too.

**The whole**

21. An edit that gives every open instance the date it has writes nothing.
22. On the CalDAV test server, with the API and a reactor, one test each for a due
    date that moves with the rule, one that moves with the schedule, one that
    appears and one that goes. What the edit did not change is as it was on the
    server.
23. The tests of E5.5 that fixed the old rules change with them: a skip counted
    from the time of the edit, and a one-time instance got the schedule's next
    point. Phase test 3 passes with no change.

### S5. Carry a new assignee rule to open instances

1. A new fixed member gets every open instance, also one that somebody claimed by
   hand. `nobody` clears them. One-time instances follow both.
2. An edit that leaves the rule as it was leaves every assignee.
3. T1 was completed by A, and T2 is open. The rotation A, B gives T2 to B, and the
   rotation B, A gives it to B too. With no finished instance T2 goes to the first
   member of each.
4. A finished last, T2 and then T3 are open, and the rule becomes the rotation A, B,
   C. T2 goes to B and T3 to C, in either order of the local copy, also when neither
   has a `created` and T3 follows T2. The next Start gives A.
5. With the same three, a one-time instance goes to A, and so does a second one.
6. T2's write fails and T3's works. The retry gives T2 to B. A retry after a lost
   answer changes nothing.
7. A member who was removed is skipped in a rotation, and a fixed one gives nobody.
8. A waiting write for the title merges with an edit of the rule: both are written.
9. An edit of the rule and the window is one write.
10. On the CalDAV test server: an edit of the rule changes `X-CALCIFY-ASSIGNEE` and
    nothing that another client wrote.

### S6. Let each template edit say whether it reaches open instances

**The API**

1. `PATCH /api/templates/{id}` without `change_open_instances`, or with `null`, is
   422, also with an empty body. It changes nothing and sends nothing.
2. With only that field it is 200, changes nothing on the template and writes no
   instance, whether `true` or `false`.
3. `settings` is 422 in `POST` and `PATCH`, and `change_open_instances` is 422 in
   `POST`. Neither is in an answer, the snapshot or `template.upserted`.
4. The published API description has `change_open_instances` as a required boolean
   of `TemplatePatch`, and has no `TemplateSettings`.

**What it does**

5. With `false`, an edit of every field at once writes no open instance. An instance
   made afterwards has all of it.
6. With `true`, one edit of the title, the window and the assignee rule gives one
   write and one `task.upserted` for each open instance, and `template.upserted`.
7. Two edits of one template, the first `true` and the second `false`, and the
   other way round: only what the `true` one changed reaches the instance.
8. A write of a `true` edit waits while a `false` edit changes the title and the
   window. It then writes the title only if the first edit changed the title, and
   the due date as the first edit worked it out.
9. An edit that changes only the list or the actions writes no instance with `true`.

**The migration.** The test opens a database that has the steps before this one,
with rows in the JSON that release wrote, as the decisions of E5.4 and E5.5 ask.

10. A row with the setting on and one with it off each read back with every other
    field as it was, accents and an emoji included. A second opening changes
    nothing, and a new template is stored in the shape of a migrated one.

**The whole**

11. `tests/test_chores.py` edits through the API with the field, and no test turns
    a setting on in the database any more. An edit during an outage still reaches
    the instance, and an unskip still deletes one that an edit renamed.
12. Phase test 3 loses `settings`, and its two edits say `false` for "Bins out" and
    `true` for "Water plants". Nothing else in it changes.
13. The `xfail` marker of `test_editing_a_live_chore` is removed, and the test
    passes on Radicale and on Stalwart. Its steps do not change.
14. The README says that each edit says whether it changes the open instances too.
15. `apply_edits_to_open_instances` is left only in the migrations and their tests.

## 4. Choices made here

- **A schedule edit leaves the due date of a one-time instance.** The phase plan
  leaves this to this plan. Its date is the day it was made and never came from the
  schedule, so a new schedule says nothing about it. Working it out again would
  only undo a postponement. Its window, title and assignee do come from the chore,
  so those follow.
- **A rotation is dealt out again over all open instances.** Giving each of them
  the next member after the newest would give several to one person. Keeping those
  whose assignee is in the new rotation would make the result depend on what
  somebody did by hand, which the design says an edit overwrites [6.6].
- **The due date is fixed whole, not only the schedule date.** The contract asks for
  the schedule date once. Applying the due rule at each try would let a later edit
  that said `false` reach the open task.
- **Merging and not queueing.** Two waiting writes of one instance could be tried in
  an order that leaves the older date. With one there is no order to get wrong.
- **Accepted limit: a template's other fields at a retry are those it then has**
  (phase plan, 1.7). So if a `true` edit of the title waits and a `false` one changes
  the title again, the retry writes the newer title.
- **Accepted limit: an edit that waits is lost in a restart,** as now. A member can
  save it again only by changing the field again.
- **Accepted limit: a date chosen by hand in the second of the edit.** An instance
  made in that second or later with its own `due`, or by a Create with an `offset`,
  gets the schedule's date if the edit changed the due rule (2.4).
- **The years of `day` in a preview** are not in the contract, which only says 422.
  They are those of `starts`.

## 5. Handed on

- **The front end** sends `change_open_instances` with every `PATCH`, and has no
  setting to show. It sends `starts` back whenever it changes a schedule, or the
  first date is cleared and set again (E5.5's plan, 2.6).
- **The phase gate:** this is the last epic that removes a marker from
  `phase_tests/test_phase_5.py`.
