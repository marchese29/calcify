# Phase 5 report: server features for the web client

Date: 2027-01-01. Phase epic: `calcify-dtz`. Main at `ed00e39` when the gate ran.

**This is a partial report. The gate does not pass.**

## Summary

- 19 of the phase's 21 planned stories are merged, in 19 pull requests (#89
  to #91, #93, #95, #96, #98 to #101, #103, #104, #106 to #114).
- One story is escalated and waits on Dan: `calcify-dtz.2.3`, the household's
  timezone and the admin flag. Its one commit (`07649ed`) is in the worktree
  `.worktrees/calcify-dtz.2.3` and is not pushed.
- Two things did not start because of it: `calcify-dtz.2.4` (the lists to
  manage, stacked on 2.3) and the whole of E5.6, editing a live chore
  (`calcify-dtz.6`), which has no epic plan and no stories yet.
- The phase test on main: 3 of 5 tests pass. `test_hosting` and
  `test_editing_a_live_chore` fail, and both are the work that did not land.
- The Stalwart check was skipped, since the gate does not pass.
- Triage deferred 2 findings. One was done by a later story and is closed;
  the other is open.
- The four bugs that were attached to the phase's epics when it was planned
  are fixed on main and closed.
- Reviewers noted 2 design gaps. Triage settled both as rework, and both are
  in the code on main.
- `calcify-dtz.1`, `.3`, `.4` and `.5` are closed. `calcify-dtz.2`,
  `calcify-dtz.6` and `calcify-dtz` stay open.

## What was built

Every API route now sits under `/api`, and the sign-in routes stay under
`/auth`. Calcify serves a folder of static files everywhere else, with the
index page for any unknown path, so the web client can be hosted at `/`. A
failed sign-in sends the browser to a plain page that offers to try again.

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

Not built: the household's timezone in the snapshot and the admin flag in
`/api/me` (written, not merged), the config setting that names the lists to
manage, and the per-edit "change this task too" with its date preview.
`POST /api/schedules/preview` exists only as the stub the contract added.

| Unit | What it added | Stories (PR, review) |
|---|---|---|
| E5.1 Phase contract (`calcify-dtz.1`) | Routes under `/api`; the phase's model types, task fields and stub routes | 1.1 (#89), 1.2 (#90), approved without final review |
| Phase test (`calcify-dtz.7`) | The failing phase 5 test, one test per feature | #91, approved |
| E5.2 Hosting the web app (`calcify-dtz.2`) | The front end at `/`; the failed sign-in page | 2.1 (#93), 2.2 (#96), approved without final review. 2.3 escalated. 2.4 not started |
| E5.3 Task states (`calcify-dtz.3`) | State and blocked reason in the codec and the API; the next instance returned from a skip; written ETags kept for the API; unskip | 3.1 (#95), 3.2 (#98), 3.3 (#99), 3.5 (#101), approved without final review; 3.4 (#100), approved |
| E5.4 Chores own their turns and history (`calcify-dtz.4`) | The one-time mark and a task's times; finished tasks by time and by template; the assignee rule on the template; rotation from the newest instance; "Do one now" | 4.1 (#103), 4.2 (#104), approved without final review; 4.3 (#106), 4.4 (#107), 4.5 (#108), approved |
| E5.5 Deadlines and schedules (`calcify-dtz.5`) | Postpone keeps the time; short-month fall-back; months after completion; the due rule; the weekend rule; the first date | 5.1 (#109), 5.2 (#110), 5.5 (#113), approved without final review; 5.3 (#111), 5.4 (#112), 5.6 (#114), approved |
| E5.6 Editing a live chore (`calcify-dtz.6`) | Nothing | Not started: waits on `calcify-dtz.2` |

"Approved without final review" is the review result the workflow recorded for
12 of the 19 merged stories.

The front-end foundation stories (`calcify-c9e`, #92, #94, #97, #102, #105)
merged during the same hours. They are not part of this phase.

## Module layout

Lines marked "new" are files added in this phase. The files that changed most
are `model/schedules.py`, `api/schemas.py`, `api/skip.py`, `model/pattern.py`
and `reactor/actions.py`.

```
src/calcify/
  app.py                 starts and stops calcify; now mounts the API under /api and the front end beside it
  frontend.py            new: a folder of static files, served everywhere outside /api and /auth
  web/                   new: the placeholder index page and sign-in-failed.html
  model/                 pure types shared by every module, no I/O
    tasks.py             a task, now with its state, blocked reason, one-time mark, created and modified; age_rank
    templates.py         a template, now with the assignee rule, the due rule and the weekend rule
    schedules.py         when instances are due: the due rule, the first date, a postponed task that keeps its time
    pattern.py           the pattern of a calendar schedule: the short-month fall-back and the weekend rule
    duration.py          lengths of time in calendar terms, now with months
    instances.py         a new instance from its template; the follow-up of a skip, worked out once
    turns.py             new: which instance of a template is the newest, the one a rotation counts from
    first_dates.py       new: saving the first date a calendar schedule gains
    kept_etags.py        new: whether anybody has touched an instance since calcify made it
    ports.py             the seams between modules; gains the FirstDates port
  codec/                 iCalendar text of one object to a task, and back
    lines.py             edits of a property's first line, for COMMENT
    reading.py, writing.py   state, blocked reason, one-time mark, CREATED and LAST-MODIFIED
  store/, state/, sources/   unchanged
  reactor/
    happened.py          what happened to a task; a one-time task runs no action
    actions.py           what actions and a template edit write; saves the first date
    follow_ups.py        the instance that follows another
  db/
    schema.py            migrations: the assignee rule moved to the template, the due rule, the weekend rule
    template_encoding.py stored form of a template, with the new fields
  api/                   the HTTP API, all under /api
    auth.py              three routers: under /api, logout, and sign-in under /auth; a failed sign-in is a 302
    schemas.py           request and response shapes, with the phase's new ones
    tasks.py             task mutations, now with start, block and unblock, and unskip
    skip.py              skip, which returns the next instance, and taking a skip back
    history.py           the chain behind a task, and now the tasks finished since a time
    templates.py         templates; Start, and "Do one now" with one_time
    schedules.py         new: POST /api/schedules/preview, still the contract's stub
tests/
  codec/test_states.py, codec/test_marks_and_times.py   new: the new task fields in the codec
  test_frontend.py       new: the static files and the index fall-back
  test_turns.py, test_first_dates.py, test_kept_etags.py   new: the three new model modules
  support/reactor.py     new: a reactor run beside the app, shared by the API tests
  support/calcify_config.py, support/browser_stack.py   new, from the front-end foundation
phase_tests/
  test_phase_5.py        new: the phase 5 test
```

## Decisions recorded by triage

All are in `docs/decisions/phase-5/`, one file per epic and one for the
stories directly under the phase epic. Every item below is marked "decided by
triage" in its file, with the date 2026-12-31 or 2027-01-01. The two deferred
items are under [Deferred findings](#deferred-findings).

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

## Escalations

| Story | Reason | Bead | State |
|---|---|---|---|
| `calcify-dtz.2.3` | Approach or behavior change. Criterion 6 asks for `timezone` as a required field of `Snapshot` in the OpenAPI schema, but no event shape has ever been in that schema: `/api/events` is a stream with no published body. The mismatch is in the epic plan (`docs/plans/phase-5/calcify-dtz.2.md`, section 3, S3 criterion 6), which triage may not edit or decide against | `calcify-dtz.2.3`, in progress, label `human`; the full note is on the bead | Waits on Dan |

The note's recommendation is to correct the criterion's wording to "`timezone`
is a required field of the `Snapshot` model's JSON schema", and to publish the
event shapes as a story of its own only if the web client will generate its
types from the schema. The reviewer would merge the commit as it stands once
the wording is settled. One rework is left after that: the parametrized
`/api/me` test in `tests/test_api_session.py` is split in two, as the epic's
review-pass rule asks.

What the escalation holds up:

- `calcify-dtz.2.4`, stacked on 2.3, is open and not started.
- `calcify-dtz.6` waits on `calcify-dtz.2`. It has no epic plan and no stories.

## Design gaps reviewers noted

| Story | Gap | Where it went |
|---|---|---|
| `calcify-dtz.1.2` | A due window had no upper limit, unlike the interval beside it (plan 1.1) | Rework agreed by triage, in `calcify-dtz.1.md`. On main `DueWindow` in `src/calcify/model/templates.py` refuses more than 36525 days. No bead |
| `calcify-dtz.5.1` | A task held at an unreadable time could no longer be postponed to a day, and the message blamed the day | Rework agreed by triage, in `calcify-dtz.5.md`. The day is taken as it is, with no time of day, as before the story, and `postponed` raises `UnwritableTask` only for the day or time asked for. No bead |

## Deferred findings

Found by `bd list --label phase:5`, by `discovered-from` links into
`calcify-dtz` and its children, and by reading the open beads created from
2026-12-31 on.

| Bead | Found in | Finding | What the tidy changed |
|---|---|---|---|
| `calcify-yno` | `calcify-dtz.4.2` | The rule for ordering by `created` was `_age_rank`, private to `api/history.py`, and S4 needed it in the model | Closed as done by `calcify-dtz.4.4` (`5cfe8ee`): `age_rank` is in `src/calcify/model/tasks.py`, and both `api/history.py` and `model/turns.py` use it. Label and link were already there |
| `calcify-j3t` | `calcify-dtz.5.2` | `test_the_search_for_points_is_bounded` in `tests/test_pattern.py` proves the bound with a wall clock | Left alone, open, P3. No later story did it: the `perf_counter() - began < 2` assertion is still on main. Label and link were already there |

The four bugs found by the front-end gap analysis before the phase, each
attached to the epic that was to fix it:

| Bead | Epic | Bug | What the tidy changed |
|---|---|---|---|
| `calcify-g9w` | `calcify-dtz.2` | A failed sign-in shows raw JSON | Label added. Closed as done by `calcify-dtz.2.2`: the callback in `src/calcify/api/auth.py` redirects to `/sign-in-failed.html` |
| `calcify-ec8` | `calcify-dtz.4` | An extra task for a stopped chore restarts its schedule | Label added. Closed as done by `calcify-dtz.4.5`: `one_time` in `src/calcify/api/templates.py`, and `src/calcify/reactor/happened.py` runs no action for a one-time task |
| `calcify-bfd` | `calcify-dtz.5` | Postponing a task with a time of day drops the time | Label added. Closed as done by `calcify-dtz.5.1`: `postponed` in `src/calcify/model/schedules.py` |
| `calcify-1pp` | `calcify-dtz.5` | A chore on the 29th to 31st skips short months | Label added. Closed as done by `calcify-dtz.5.2`: `_points` in `src/calcify/model/pattern.py` |

None of the four got a `discovered-from` link. They came from the gap analysis
and not from a story, and neither their text nor a decisions file names a
source. Each keeps its parent epic.

`calcify-c27` (two far-off date cases left after the 2100 rule) was created on
2026-12-31 and is open, but it is not part of this phase: it was found in
`calcify-avp`, and no phase 5 story or file is named in it. Left alone.

## Phase test

On main at `ed00e39`, after `git pull` and `uv sync --locked`, on Radicale:

```
uv run pytest phase_tests/test_phase_5.py --runxfail
2 failed, 3 passed in 11.13s
```

| Test | Result | Why |
|---|---|---|
| `test_hosting` | Failed | `/api/me` does not say whether the member is the admin. That is `calcify-dtz.2.3` |
| `test_task_states` | Passed | |
| `test_chore_turns_and_history` | Passed | |
| `test_deadlines_and_schedules` | Passed | |
| `test_editing_a_live_chore` | Failed | `PATCH /api/templates/{id}` refuses `change_open_instances` with 422. That is E5.6 |

The two failing tests still carry their `xfail` marker, so the suite is green
in CI without `--runxfail`. The other three markers are gone.

## Stalwart run

Not run. The gate skips the Stalwart check when it does not pass. CI ran both
the Radicale and the Stalwart jobs on each of the merged pull requests.

## Beads at the gate

Closed, since every story under them is closed: `calcify-dtz.1`,
`calcify-dtz.3`, `calcify-dtz.4` and `calcify-dtz.5`.

Left open: `calcify-dtz.2` (2.3 in progress, 2.4 open), `calcify-dtz.6` (no
stories yet) and `calcify-dtz` itself, which Dan closes when he says go.

## To finish the phase

1. Dan answers the escalation on `calcify-dtz.2.3`.
2. Run the phase workflow again. It picks up the worktree of 2.3, then 2.4,
   then plans and runs E5.6.
3. Run this gate again, with the Stalwart check.
