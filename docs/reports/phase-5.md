# Phase 5 report: server features for the web client

Date: 2027-01-01. Phase epic: `calcify-dtz`. Main at `e59e9bd` when the gate ran.

**The gate passes.** Every story is merged and the phase test passes on main.

It replaces the partial report of the third run (main at `6259f89`).

## Summary

- All 29 stories of the phase are merged, in 29 pull requests (#89 to #91,
  #93, #95, #96, #98 to #101, #103, #104, #106 to #116, #119 to #124). Two of
  them merged in this run: 6.5 (#123) and 6.6 (#124).
- The escalation of `calcify-dtz.6.5` is settled. Main was merged into its
  branch, the pull request was pointed at main, all four checks passed, and
  it merged. 6.6 followed the same way.
- The phase test on main: 5 of 5 tests pass, and no `xfail` marker is left in
  it.
- The Stalwart check passes: both CI jobs on main, and both Stalwart commands
  run locally.
- Triage deferred 2 findings in the whole phase, both in the first run. One
  is closed as done and the other is open. This run's tidy changed nothing.
- Reviewers noted 5 design gaps. Triage settled four as rework and accepted
  one as it is. All five are on main now. 6.5 and 6.6 added none in this run.
- `calcify-dtz.1` to `calcify-dtz.6` are closed. `calcify-dtz` stays open for
  Dan.

## What was built

Every API route now sits under `/api`, and the sign-in routes stay under
`/auth`. Calcify serves a folder of static files everywhere else, with the
index page for any unknown path, so the web client can be hosted at `/`. A
failed sign-in sends the browser to a plain page that offers to try again.

The snapshot on the event stream carries the household's timezone, and
`/api/me` says whether the member is the admin. The config can name the lists
to manage with `only_lists`, as the other choice beside `exclude_lists`; a
config with both is refused.

A task can be in progress, or blocked with a reason, and a skip can be taken
back. A skip returns the instance it made. The blocked reason is stored in the
task's `COMMENT`, so other clients show it.

The who-gets-it rule is on the chore and no longer on its Create action, and a
rotation counts from the chore's newest instance. "Do one now" makes a
one-time task that runs none of the chore's actions, so it works on a stopped
chore and leaves it stopped. Finished tasks can be listed by time and by
chore.

A chore has a due rule: due on the schedule date, due a number of days after
it, or no deadline. A calendar schedule can move a date off the weekend, and a
chore on the 29th to the 31st falls back to the last day of a short month. An
after-completion schedule can count in months. Postponing a task to a day
keeps its time of day. A chore's first date is saved the first time an
instance is made.

`POST /api/schedules/preview` gives the next dates a schedule and a due rule
would make, each as a schedule date and a due date. An edit of a chore writes
to its open tasks only the fields the edit changed, so a field that an Update
action or another client set is kept. An open task's new due date is worked
out once for each edit, and a second edit that arrives while the first write
still waits merges with it.

An edit of the due rule or the schedule reaches open tasks by the phase's
rules. An edit of the due rule alone keeps a task's schedule date and applies
the new rule to it. A changed schedule, a former "no deadline" or a missing
due date is worked out afresh. A one-time task follows the due rule but not a
schedule edit, and never sets the chore's first date. Each edit carries the
time it was saved, so a task made since the edit does not get the window
twice.

New in this run:

- A new assignee rule reaches open tasks (6.5). A fixed member gets every
  open task of the chore. A rotation is dealt out again over the open
  ordinary tasks, oldest first, counting from the last finished one, and no
  open task's present assignee is read, so a retried write gives the same
  member. A one-time task gets who the next turn would go to. A task held in
  two lists while a move is half seen takes one turn.
- Each edit says whether it reaches the open tasks (6.6).
  `PATCH /api/templates/{id}` takes a required `change_open_instances`, which
  is part of the edit and stored nowhere. The template's old setting,
  `settings.apply_edits_to_open_instances`, is gone from the API, the model
  and the database, with a migration that removes it from stored templates.

| Unit | What it added | Stories (PR, review) |
|---|---|---|
| E5.1 Phase contract (`calcify-dtz.1`) | Routes under `/api`; the phase's model types, task fields and stub routes | 1.1 (#89), 1.2 (#90), approved without final review |
| Phase test (`calcify-dtz.7`) | The failing phase 5 test, one test per feature | #91, approved |
| E5.2 Hosting the web app (`calcify-dtz.2`) | The front end at `/`; the failed sign-in page; the timezone and the admin flag; `only_lists` | 2.1 (#93), 2.2 (#96), 2.4 (#116), approved without final review; 2.3 (#115), approved |
| E5.3 Task states (`calcify-dtz.3`) | State and blocked reason in the codec and the API; the next instance returned from a skip; written ETags kept for the API; unskip | 3.1 (#95), 3.2 (#98), 3.3 (#99), 3.5 (#101), approved without final review; 3.4 (#100), approved |
| E5.4 Chores own their turns and history (`calcify-dtz.4`) | The one-time mark and a task's times; finished tasks by time and by template; the assignee rule on the template; rotation from the newest instance; "Do one now" | 4.1 (#103), 4.2 (#104), approved without final review; 4.3 (#106), 4.4 (#107), 4.5 (#108), approved |
| E5.5 Deadlines and schedules (`calcify-dtz.5`) | Postpone keeps the time; short-month fall-back; months after completion; the due rule; the weekend rule; the first date | 5.1 (#109), 5.2 (#110), 5.5 (#113), approved without final review; 5.3 (#111), 5.4 (#112), 5.6 (#114), approved |
| E5.6 Editing a live chore (`calcify-dtz.6`) | The schedule preview; an edit writes only the fields it changed; one due date for each edit; a new due rule, schedule or assignee rule carried to open instances; `change_open_instances` on each edit | 6.1 (#119), 6.2 (#120), 6.4 (#122), approved without final review; 6.3 (#121), 6.5 (#123), 6.6 (#124), approved |

"Approved without final review" is the review result the workflow recorded for
16 of the 29 stories. 6.5 had that result in the third run, after one rework
cycle. It was reviewed again in this run, after its conflict was resolved,
and approved with no further cycle.

The front-end foundation stories (`calcify-c9e`, #92, #94, #97, #102, #105,
#117) and its follow-up `calcify-3yb` (#118) merged during the same hours.
They are not part of this phase, but two of their files show in the tree
below: `src/calcify/clock.py` and `tests/test_pinned_day.py`.

## Module layout

Lines marked "new" are files added in this phase. The files that changed most
are `model/schedules.py`, `api/schemas.py`, `api/skip.py`, `model/pattern.py`
and `reactor/actions.py`.

```
src/calcify/
  app.py                 starts and stops calcify; mounts the API under /api and the front end beside it
  config.py              the config file; now with only_lists, refused beside exclude_lists
  clock.py               new, from the front-end foundation: the real clock, or one pinned to a day for tests
  frontend.py            new: a folder of static files, served everywhere outside /api and /auth
  web/                   new: the placeholder index page and sign-in-failed.html
  model/                 pure types shared by every module, no I/O
    tasks.py             a task, now with its state, blocked reason, one-time mark, created and modified; age_rank
    templates.py         a template, now with the assignee rule, the due rule and the weekend rule; no setting for edits
    schedules.py         when instances are due: the due rule, the first date, a postponed task that keeps its time, preview
    pattern.py           the pattern of a calendar schedule: the short-month fall-back, the weekend rule, START_YEARS
    duration.py          lengths of time in calendar terms, now with months
    instances.py         a new instance from its template; the follow-up of a skip; which copied fields an edit changed
    assignment.py        who an instance goes to; dealt_assignee deals the turns again over the open instances
    changes.py           what changed in the templates; an edit carries the time it was saved and whether it reaches open instances
    turns.py             new: the order of a template's instances, oldest first, and the newest, the one a rotation counts from
    first_dates.py       new: saving the first date a calendar schedule gains
    kept_etags.py        new: whether anybody has touched an instance since calcify made it
    config.py            the config as the model sees it, with only_lists
    ports.py             the seams between modules; gains the FirstDates port
  codec/                 iCalendar text of one object to a task, and back
    lines.py             edits of a property's first line, for COMMENT
    reading.py, writing.py   state, blocked reason, one-time mark, CREATED and LAST-MODIFIED
  store/
    store.py             the CalDAV store; lists gives only the lists the config chooses
  state/, sources/       unchanged
  reactor/
    happened.py          what happened to a task; a one-time task runs no action
    actions.py           what actions and a template edit write: the changed fields, the due date table of an edit, the new assignee, merged waiting writes
    steps.py             the failure rule for task writes; a waiting rewrite names its fields, whether it reassigns, and the writes it replaces
    follow_ups.py        the instance that follows another
  db/
    schema.py            migrations: the assignee rule moved to the template, the due rule, the weekend rule, the edit setting removed
    template_encoding.py stored form of a template, with the new fields
  api/                   the HTTP API, all under /api
    auth.py              three routers: under /api, logout, and sign-in under /auth; a failed sign-in is a 302; /api/me has admin
    schemas.py           request and response shapes, with the phase's new ones; TemplatePatch has change_open_instances
    wire.py              the model on the wire; the snapshot has the timezone
    template_bodies.py   template request bodies as model objects; shared with the schedule preview
    template_catalog.py  the stored templates and their changes; times each edit, and tells whether it reaches open instances
    tasks.py             task mutations, now with start, block and unblock, and unskip
    skip.py              skip, which returns the next instance, and taking a skip back
    history.py           the chain behind a task, and now the tasks finished since a time
    templates.py         templates; an edit with change_open_instances; Start, and "Do one now" with one_time
    schedules.py         new: POST /api/schedules/preview
tests/
  codec/test_states.py, codec/test_marks_and_times.py   new: the new task fields in the codec
  test_frontend.py       new: the static files and the index fall-back
  test_turns.py, test_first_dates.py, test_kept_etags.py   new: the three new model modules
  test_api_schedules.py  new: the schedule preview route
  test_template_edits_caldav.py   new: what a template edit writes to an open instance on a real CalDAV server
  reactor/test_template_edits.py, reactor/test_applying_edits.py   the edit rules, and waiting writes that merge
  test_assignment.py     the assignee rules, now with the turns dealt again over open instances
  store/test_lists.py, state/test_lists_caldav.py   only_lists in the store and on a real server
  support/reactor.py     new: a reactor run beside the app, shared by the API tests
  support/calcify_config.py, support/browser_stack.py, support/household.py, test_pinned_day.py   new, from the front-end foundation
phase_tests/
  test_phase_5.py        new: the phase 5 test
```

## Decisions recorded by triage

All are in `docs/decisions/phase-5/`, one file per epic and one for the
stories directly under the phase epic. Every item below is marked "decided by
triage" in its file, with the date 2026-12-31 or 2027-01-01. The two deferred
items are under [Deferred findings](#deferred-findings).

The decisions of 6.5 came to main with #123 in this run. 6.6 recorded none.

### Stories directly under the phase epic (`calcify-dtz.md`)

- Step 3 of `test_hosting` checks the failed sign-in against plan 1.8: the `Location` is `/sign-in-failed.html`, and the page is 200, HTML, not the index page, and links to `/auth/login`. (decided by triage)
- The phase tests have one helper that posts to `/templates/{id}/instances`, `make_instance`, which always checks `list_id` and `prev_uid=None`. (decided by triage)
- Rule: a phase test step that follows a redirect also shows that the page it lands on is not the index page. (decided by triage)

### E5.1 Phase contract (`calcify-dtz.1.md`)

- `src/calcify/api/auth.py` has three routers, each named for its place: `api_router`, `logout_router` and `sign_in_router`. (decided by triage)
- Failure messages in tests name the path the test calls, with its `/api` prefix. (decided by triage)
- `DueWindow` refuses a length of more than 36525 days, the limit of `AfterCompletionSchedule`. See [Design gaps](#design-gaps-reviewers-noted). (decided by triage)
- A test of a type that refuses values also constructs the smallest value it accepts. (decided by triage)
- The three `DueRule` bodies of plan 1.3 are parsed through `SchedulePreviewRequest` in a test. (decided by triage)
- The `FULL` task in `tests/test_api_wire.py` sets every field a finished task can show, `one_time` included. (decided by triage)

### E5.2 Hosting the web app (`calcify-dtz.2.md`)

- Accepted: `calcify-dtz.2.2` edits `tests/test_api_events.py`, which the plan lists for S3. (decided by triage)
- `calcify.frontend` decides from `scope['path']` alone and does not handle an ASGI `root_path`. Running below a root path is a design change. (decided by triage)
- The check that an API route exists only under `/api` is three tests in `tests/test_api_session.py`, none of which picks its answer from the method. (decided by triage)
- A test that expects a sign-in to work checks the status and the `Location` together, `(302, '/')`. (decided by triage)
- The docstring of `TaskStore.lists` in `src/calcify/model/ports.py` says the same as `CalDavStore.lists`: the task lists the config chooses. `calcify-dtz.2.4` edits it though the plan does not list the file. (decided by triage)
- The warning for a name in `only_lists` or `exclude_lists` that the account has nothing for says "which is no task list on the account", as the README does. (decided by triage)
- Rule: a parametrized test states one claim; when the expected answer depends on a parameter, the cases are separate tests. (decided by triage)

### E5.3 Task states (`calcify-dtz.3.md`)

- `edit` in `src/calcify/codec/lines.py` spells out the three edits of a property's first line as separate branches. (decided by triage)
- `FirstLine` stays a pair of fields and is not split into one type per operation. (decided by triage)
- The comment in `_check` above the blocked-reason refusal says that the state is checked as well as the reason, and why. (decided by triage)
- The docstring of `FULL` in `tests/test_api_tasks.py` says that it sets every field of `TaskPatch` but the state and its reason. (decided by triage)
- The section headers in `src/calcify/api/schemas.py` all have the form `# --- Name ---`. (decided by triage)
- `move` is a public method of `InMemoryTaskStore`, with a test; S5 touches three test support files beyond the plan's list for it. (decided by triage)
- Rule: a thing another client can do to the server is a public method of `InMemoryTaskStore`; no subclass in the tests touches its private attributes. (decided by triage)
- Rule: an element of the list that `edit` builds is one content line; a place that puts more than one in an element says so in a comment. (decided by triage)

### E5.4 Chores own their turns and history (`calcify-dtz.4.md`)

- Accepted: `tests/support/reactor.py` holds `reacting` and `SavedCheckpoint`, though the plan's file list for S4 does not name it. (decided by triage)
- The comment above `Task.created` and `Task.modified` states what the codec does with them. (decided by triage)
- The docstring of `wire_finished_task` states its precondition, and the module docstring of `api/history.py` names both things the module holds. (decided by triage)
- `tests/test_api_instances.py` has a test that starts a template with a fixed current member and an empty body and expects no assignee, so that S4's change of behavior shows in its diff. (decided by triage)
- The migration tests in `tests/db/test_templates.py` insert old rows as the release stored them: compact JSON with raw UTF-8. (decided by triage)
- `tests/test_api_skip.py` proves that an unskip gives the turn back with a test that fails when the unskip leaves the follow-up behind. (decided by triage)
- `test_doing_a_chore_once_does_not_use_up_a_turn` uses instances put in the store at known times. (decided by triage)

### E5.5 Deadlines and schedules (`calcify-dtz.5.md`)

- Accepted: `parse_interval` matches the months pattern to choose a parser, and `Months.parse` matches it again. (decided by triage)
- Accepted: `_interval` sits beside `_duration` in both `api/schemas.py` and `db/template_encoding.py`. (decided by triage)
- Accepted: S5 shows the weekend rule through the three occurrence functions and has no test of a caller; S6's caller tests include a weekend rule. (decided by triage)
- Accepted: `_dated` in `model/schedules.py` returns the schedule with its first date and that date as a pair. (decided by triage)
- A task held at a time with no day in the household's timezone is postponed by taking the day given as it is. See [Design gaps](#design-gaps-reviewers-noted). (decided by triage)
- `test_a_due_date_that_cannot_be_written_is_refused` uses `LA` directly. (decided by triage)
- `_points` in `model/pattern.py` reads as three steps with early returns. (decided by triage)
- `check_pattern` parses the pattern text twice; the parts are not handed through. (decided by triage)
- `next_after_skip` works the occurrence out once and refuses the skip straight from it. (decided by triage)
- `_schedule_date` catches `OverflowError` only around taking the window off. (decided by triage)
- The due rule is applied to a schedule date by `_occurrence` and to a moment by one helper beside it. (decided by triage)
- A test in `tests/test_schedules.py` whose name speaks of the schedule date compares the whole pair. (decided by triage)
- A migration test that a later step also changes compares the whole row. (decided by triage)
- `test_the_first_occurrence_is_on_the_moved_day` has both sides of "if the first date allows it". (decided by triage)
- The docstrings of both `CalendarSchedule` classes say that the schedule date is the point as the weekend rule moves it. (decided by triage)
- `first_allowed` begins its search on the first day that the weekend rule does not move to before `day`. (decided by triage)
- The saving of a first date is in `src/calcify/model/first_dates.py`, a module S6 adds beyond its file list. (decided by triage)
- `TaskActions` has one helper that reads a template or raises `NotFound`, and one that saves its first date. (decided by triage)
- `_next_instance` in `api/skip.py` asks `action_after_skip` before it saves the first date, and `next_after_skip` asks again, with a comment. (decided by triage)

### E5.6 Editing a live chore (`calcify-dtz.6.md`)

- Accepted: `preview` in `src/calcify/model/schedules.py` asks for each date twice, once with the chore's due rule and once with `SameDay()`, so that it holds no date rule of its own. A comment at the call says so. (decided by triage)
- Accepted: the preview answers 422 for a day in range when a calendar pattern without `starts` has its first date after 2199. See [Design gaps](#design-gaps-reviewers-noted). (decided by triage)
- Accepted: `CopiedField`, `changed_fields` and `changes_of` in `src/calcify/model/instances.py` each spell out the five names of `Copied`; a test loops over `fields(Copied)` to catch a missing one. (decided by triage)
- Accepted: S2 changes one assertion in `tests/reactor/test_applying_edits.py`, a file outside its list: after an Update action and a title edit, the instance keeps the Update's priority. (decided by triage)
- Accepted, from 6.5: S5 adds the field `reassigns` to `Rewrite` in `src/calcify/reactor/steps.py`, a file outside its list. A waiting write has to say that it gives the instance an assignee, so that a later edit that merges with it carries that on. (decided by triage)
- The years a first date may be in have one name, `START_YEARS` in `src/calcify/model/pattern.py`, a file S1 changes beyond its list. The bounds of `SchedulePreviewRequest.day` are built from it. (decided by triage)
- `test_a_preview_ends_before_the_year_10000` has both ways a list ends, an `OverflowError` and a calendar pattern with no point left, and compares the whole list of pairs. (decided by triage)
- A rewrite sets an instance's due date and the alarm that comes or goes with it in one named function, `_with_due` in `src/calcify/reactor/actions.py`. (decided by triage)
- Each row of the alarm table in `test_a_schedule_edit_sets_the_alarm_with_the_due_date` that starts with an alarm starts with another client's. (decided by triage)
- `rewrites` resolves the waiting rewrites of the edited template once, and a new write takes the place of every one that belongs to its instance: `Write.replaces` names all of them. A test has a UID in two lists. (decided by triage)
- `test_a_second_edit_merges_after_the_instance_moved_list` counts the tries of the pass after the second edit. (decided by triage)
- A test has a write fail after an edit saved a first date, and shows that later tries change neither the first date nor the due date. (decided by triage)
- From 6.4: an edit saves a first date only when at least one open ordinary instance has its schedule date worked out afresh (phase plan 1.7). An edit of only the due rule whose open instances all keep their schedule date leaves `starts` `null` and tells no `TemplateStarted`. (decided by triage)
- From 6.4: one named step in `src/calcify/reactor/actions.py`, `_kept_occurrence`, answers which occurrence an open instance keeps through an edit, if any. The date calculation and the first date rule both ask it, so the rows of the table in epic plan 2.4 are in one place. (decided by triage)
- From 6.5: the tests that an order of instances without `CREATED` follows `X-CALCIFY-PREV` use UIDs that sort against the links. (decided by triage)
- From 6.5: the lost-answer case of `test_a_retried_write_gives_the_same_turn` compares the server's copy of the instance before and after the retry, ETag included. (decided by triage)
- From 6.5: `TaskActions._rewrite` reads the members only for a rewrite that reassigns. (decided by triage)
- From 6.5: `dealt_assignee` in `src/calcify/model/assignment.py` deals one turn for each UID, not for each list and UID. See [Design gaps](#design-gaps-reviewers-noted). (decided by triage)
- From 6.4: "changes nothing an instance has" (epic plan 2.3) is judged for each instance, not for the edit as a whole. `rewrites` builds no write for an open instance when the edit changed none of the five copied fields and gives that instance no occurrence, and a write that waits for it stays as it is, with its step and its failed tries. See [Design gaps](#design-gaps-reviewers-noted). (decided by triage)
- From 6.4: a parametrized test's table holds only what differs between its cases. (decided by triage)
- Rule, from 6.5: a test that an order follows `X-CALCIFY-PREV` links gives the instances UIDs that sort the other way. (decided by triage)
- Rule: a test that claims two edits merge into one waiting write tells one waiting write from two. (decided by triage)
- Rule: a test of `preview` compares the whole list of pairs. (decided by triage)
- Rule: a comment in a test names what it is about and does not lean on the comment of the test before it. (decided by triage)

One thing for Dan to know about the 6.4 decision on "changes nothing an
instance has". Its text in the decisions file names the five copied fields
and the occurrence. When main was merged into the branch of 6.5 (`c57872e`),
the condition in `rewrites` gained a third part: an instance is not skipped
when the edit changed the assignee rule. Without it, 11 tests of 6.5 failed.
The code and the tests are right by epic plan 2.5, and the review after the
merge approved it, but the decision's text was not extended to say so.

## Escalations

All three are settled.

| Story | Reason | Bead | State |
|---|---|---|---|
| `calcify-dtz.2.3` | Approach or behavior change. Criterion 6 asked for `timezone` as a required field of `Snapshot` in the OpenAPI schema, but no event shape has ever been in that schema | `calcify-dtz.2.3`, closed | Settled. Dan chose to correct the plan's wording (`f084fb8`, `docs/plans/phase-5/calcify-dtz.2.md`, S3 criterion 6). Merged as #115 |
| `calcify-dtz.6.4` | CI check failed: no checks ran on #122. The pull request conflicted with its base in `tests/test_pinned_day.py`, and GitHub runs no pull request workflow on a conflicting pull request | `calcify-dtz.6.4`, closed. It still has the label `human` | Settled. Main was merged into the branch (`22179f3`), #122 was pointed at main, and it merged at `6259f89` |
| `calcify-dtz.6.5` | CI check failed: no checks had run on the head of #123. The pull request conflicted with its base, the merged branch of 6.4, in `docs/decisions/phase-5/calcify-dtz.6.md` | `calcify-dtz.6.5`, closed; the full note is on the bead | Settled in this run. Main was merged into the branch (`c57872e`, then `c46347c`), both sets of decisions were kept, #123 was pointed at main, all four checks passed, and it merged at `ecb2bd6` |

On `calcify-dtz.6.5`: the conflict in the decisions file was not the only
thing the merge had to settle. Main's rework of 6.4 made `rewrites` skip an
instance the edit changes nothing on, and that skipped an edit of the
assignee rule alone. The merge commit `c57872e` fixed it, as described at the
end of the section above. The story was reviewed again after the merge and
approved with no rework cycle.

`calcify-dtz.6.6` (#124) was held up by that escalation and was never
escalated itself. The branch of 6.5 and then main were merged into its branch
(`18fc126`, `2d93049`), its four checks passed, and it merged at `e59e9bd`.
The workflow now brings a stacked story level with its base before it waits
for checks (`a67e73f`), which is what the escalations of 6.4 and 6.5 lacked.

## Design gaps reviewers noted

Five in the phase. 6.5's second review and 6.6 noted none.

| Story | Gap | Where it went |
|---|---|---|
| `calcify-dtz.1.2` | A due window had no upper limit, unlike the interval beside it (plan 1.1) | Rework agreed by triage, in `calcify-dtz.1.md`. On main `DueWindow` in `src/calcify/model/templates.py` refuses more than 36525 days. No bead |
| `calcify-dtz.5.1` | A task held at an unreadable time could no longer be postponed to a day, and the message blamed the day | Rework agreed by triage, in `calcify-dtz.5.md`. The day is taken as it is, with no time of day, as before the story, and `postponed` raises `UnwritableTask` only for the day or time asked for. No bead |
| `calcify-dtz.6.1` | The schedule preview refuses a day in range when the pattern's first date falls after 2199 (`src/calcify/model/schedules.py`; `tests/test_api_schedules.py`) | Accepted by triage, in `calcify-dtz.6.md`. A Start of such a template on that day is refused the same way, and the preview shows what a Start would give. The test has the case as "no first date to give". No bead |
| `calcify-dtz.6.4` | A schedule edit replaces a one-time instance's waiting write with an identical one (`rewrites` and `_occurrence_again` in `src/calcify/reactor/actions.py`; `_apply` in `src/calcify/reactor/reactor.py`; epic plan 2.3 and 2.4) | Rework agreed by triage, in `calcify-dtz.6.md`, and on main (`36b9b1c`). `rewrites` builds no write for an instance the edit changes nothing on, and a write that waits for it stays as it is, with its failed tries. A test in `tests/reactor/test_applying_edits.py` tells this by the tries of the waiting write. No bead |
| `calcify-dtz.6.5` | An instance held in two lists during a move takes two turns of the rotation (`dealt_assignee` in `src/calcify/model/assignment.py`; epic plan 2.5, which is silent on it; the S3 decision on `Write.replaces`) | Rework agreed by triage, in `calcify-dtz.6.md`, and on main since #123 (`5327149`): one turn for each UID, so both copies get the same member. A case in `tests/test_assignment.py` has an open instance in two lists. No bead |

## Deferred findings

Found by `bd list --label phase:5`, by `discovered-from` links into
`calcify-dtz` and its children, and by reading the beads created from
2026-12-30 on. This run found no new one: no bead was created since
`calcify-dtz.6.6` at 18:05 UTC on 2027-01-01, and the Deferred section of
`calcify-dtz.6.md` is empty. The tidy changed nothing in this run. The
changes below are those of the first run.

| Bead | Found in | Finding | What the tidy changed |
|---|---|---|---|
| `calcify-yno` | `calcify-dtz.4.2` | The rule for ordering by `created` was `_age_rank`, private to `api/history.py`, and S4 needed it in the model | Closed as done by `calcify-dtz.4.4` in the first run (`5cfe8ee`): `age_rank` is in `src/calcify/model/tasks.py`, and both `api/history.py` and `model/turns.py` use it. Left alone in this run |
| `calcify-j3t` | `calcify-dtz.5.2` | `test_the_search_for_points_is_bounded` in `tests/test_pattern.py` proves the bound with a wall clock | Left alone, open, P3. No later story did it: 6.5 and 6.6 touched neither `tests/test_pattern.py` nor `model/pattern.py`, and the `perf_counter() - began < 2` assertion is still on main, at line 172. Label and link were already there |

The four bugs found by the front-end gap analysis before the phase, each
attached to the epic that was to fix it. All four were labelled and closed in
the first run, and were left alone in this one:

| Bead | Epic | Bug | What the tidy changed |
|---|---|---|---|
| `calcify-g9w` | `calcify-dtz.2` | A failed sign-in shows raw JSON | First run: label added, closed as done by `calcify-dtz.2.2` (the callback in `src/calcify/api/auth.py` redirects to `/sign-in-failed.html`) |
| `calcify-ec8` | `calcify-dtz.4` | An extra task for a stopped chore restarts its schedule | First run: label added, closed as done by `calcify-dtz.4.5` (`one_time` in `src/calcify/api/templates.py`; `src/calcify/reactor/happened.py` runs no action for a one-time task) |
| `calcify-bfd` | `calcify-dtz.5` | Postponing a task with a time of day drops the time | First run: label added, closed as done by `calcify-dtz.5.1` (`postponed` in `src/calcify/model/schedules.py`) |
| `calcify-1pp` | `calcify-dtz.5` | A chore on the 29th to 31st skips short months | First run: label added, closed as done by `calcify-dtz.5.2` (`_points` in `src/calcify/model/pattern.py`) |

None of the four has a `discovered-from` link. They came from the gap analysis
and not from a story, and neither their text nor a decisions file names a
source. Each keeps its parent epic.

Three other beads were looked at and left alone:

- `calcify-c27` (two far-off date cases left after the 2100 rule), open. It
  was found in `calcify-avp`, and names no phase 5 story or file.
- `calcify-3yb` (the two Done today tasks can swap order), closed by #118. It
  was found in `calcify-c9e.5`, the front-end foundation.
- `calcify-zul` ("Phase 5: Faster change notices"), a closed epic that
  carries the `phase:5` label. It is the JMAP push work that was built in
  phase 4 (`docs/decisions/phase-4/calcify-zul.1.md`), from before the phases
  were renumbered. It is no deferred finding and was not touched; the label
  and the title are out of date.

## Phase test

On main at `e59e9bd`, after `git pull` and `uv sync --locked`, on Radicale:

```
uv run pytest phase_tests/test_phase_5.py --runxfail
5 passed in 11.02s
```

| Test | Result |
|---|---|
| `test_hosting` | Passed |
| `test_task_states` | Passed |
| `test_chore_turns_and_history` | Passed |
| `test_deadlines_and_schedules` | Passed |
| `test_editing_a_live_chore` | Passed |

6.6 took the last `xfail` marker off, so the file has none left and
`--runxfail` changes nothing.

## Stalwart run

The breakdown (section 7, item 4) runs Radicale and Stalwart on every pull
request and every push to main, as two jobs of
`.github/workflows/test.yml`. The Tests workflow, the lint workflow and the
browser tests all passed on main at `e59e9bd`, and the `stalwart` check
passed on #123 and #124 before each merged.

The gate also ran the two commands `.claude/review-loop.md` gives, locally in
Docker, on main at `e59e9bd`:

```
uv run pytest phase_tests --caldav-server=stalwart
24 passed in 194.97s

uv run pytest --caldav-server=stalwart
3373 passed in 341.35s
```

Nothing failed and nothing was skipped.

## Beads at the gate

Closed, since every story under them is closed: `calcify-dtz.1`,
`calcify-dtz.3`, `calcify-dtz.4` and `calcify-dtz.5` in the first run,
`calcify-dtz.2` in the second, and `calcify-dtz.6` in this one.

Left open: `calcify-dtz` itself, which Dan closes when he says go. It blocks
`calcify-dxo`, Phase 6: Dashboard.

## Left for Dan

1. Close `calcify-dtz` to open phase 6.
2. `calcify-j3t`, open, P3: the wall-clock assertion in
   `tests/test_pattern.py`.
3. Optional housekeeping: the label `human` on the closed `calcify-dtz.6.4`,
   the `phase:5` label on `calcify-zul`, and the wording of the 6.4 decision
   noted above.
