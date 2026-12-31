# Phase 3 report: chores

Date: 2026-12-30. Phase epic: `calcify-skx`. Main at `d25da47` when the gate ran.

## Summary

- Every story of phase 3 is merged: 26 stories in 26 pull requests (#49 to #74).
- The phase test passes on main, against Radicale and against Stalwart.
- The full test suite passes on both servers: 1993 passed on each.
- One thing went to Dan, at planning: the plan needed two design changes. Dan
  agreed to both on 2026-12-30 and the design has them. No story was escalated
  after that.
- Triage deferred 3 findings. Later stories already did 2 of them, and 1 is
  open (`calcify-9k3`). The gate also closed `calcify-ilu`, a phase 2
  follow-up that the phase 3 contract settled.
- Reviewers noted 4 design gaps in the merged stories. Triage accepted 3 as
  they are, and story 7.1 closed the fourth.
- The full suite on Stalwart took 574 s at the gate. Agents run it with a
  590 s limit, so `calcify-vzv` (cut the Stalwart test time) is due before
  phase 4.
- `calcify-skx` stays open until Dan says go.

## What was built

A member defines a chore as a template: a title, notes, priority, tags, an
alarm, a list, a schedule and the actions to run when an instance is
completed. Templates live in the database and reach every open stream.
Starting a template creates its first instance. When an instance is
completed, through calcify or by another CalDAV client, the reactor runs the
template's actions: it creates the follow-ups, with their due dates and
assignees, and updates the open instances of other templates. Reopening an
instance deletes the follow-ups nobody touched. Deleting or cancelling an
instance stops its chore. A template edit reaches the open instances of the
template. A write that fails is tried again after each sync pass, and after a
restart calcify catches up from one saved checkpoint time without making a
follow-up twice.

| Unit | What it added | Stories (PR, review) |
|---|---|---|
| E3.1 Phase contract (`calcify-skx.1`) | The template types, the reactor's ports, the wire shapes and the template events | 1.1 (#49, approved) |
| Phase test (`calcify-skx.10`) | The failing phase 3 test, which story 7.3 made pass | #55, approved without final review |
| E3.2 Templates in the database (`calcify-skx.2`) | Templates stored as JSON, the reactor's definitions and checkpoint over the database, templates on the event stream, and the routes that create, change and delete a template | 2.1 (#50), 2.2 (#51), approved; 2.3 (#53), 2.4 (#56), approved without final review; 2.5 (#57, approved) |
| E3.3 Schedules (`calcify-skx.3`) | Calendar patterns that can't give due dates are refused; due dates worked out for calendar and after-completion schedules; new instances built from a template | 3.1 (#52), 3.2 (#54), approved without final review |
| E3.4 Reactor (`calcify-skx.4`) | The local copy says when a sync pass has ended and gives every held task; one failure rule for task writes; a template's actions run when an instance is completed; catching up from the checkpoint after a restart | 4.1 (#58), 4.2 (#59), 4.3 (#60), 4.4 (#61), approved |
| E3.8 Start a template (`calcify-skx.8`) | `POST` to a template's `/instances`, and tests of refused schedules through the template routes | 8.1 (#62, approved without final review), 8.2 (#63, approved) |
| E3.5 Actions (`calcify-skx.5`) | Follow-ups created with derived UIDs, Updates to a template's open instances, and the reactor started and stopped by the app | 5.1 (#64, approved); 5.2 (#65), 5.3 (#66), approved without final review |
| E3.6 Built-in rules (`calcify-skx.6`) | Un-completing deletes the untouched follow-ups; tests that deleting or cancelling an instance stops its chore | 6.1 (#67, approved without final review), 6.2 (#68, approved) |
| E3.7 Template edits reach open instances (`calcify-skx.7`) | A write to an open instance follows it to another list; what a template edit writes; edits applied as they are made | 7.1 (#69, approved without final review), 7.2 (#70, approved), 7.3 (#71, approved without final review) |
| E3.10 Chore scenarios end to end (`calcify-skx.9`) | Shared helpers that run calcify as a process, and chore tests across a stop and restart and through an outage of the CalDAV server | 9.1 (#72, approved); 9.2 (#73), 9.3 (#74), approved without final review |

"Approved without final review" is the review result the workflow recorded for
13 of the 26 stories.

## Module layout

Lines marked "new" are files or packages added in this phase. The other files
that changed most are `state/local_copy.py`, `db/database.py`,
`api/schemas.py`, `api/events.py`, `api/templates.py` and `app.py`.

```
src/calcify/
  app.py                 starts and stops calcify: config, first sync, poll loop, and now the reactor
  config.py              loads the TOML config file
  subscriber.py          one subscriber's queue of changes (moved out of state/ by the phase 2 follow-ups)
  model/                 pure types shared by every module, no I/O
    tasks.py             tasks, task lists and members
    templates.py         new: templates, their schedules, due rules, assignee rules and actions
    pattern.py           new: the pattern of a calendar schedule (an RRULE value); the only user of dateutil
    schedules.py         new: when instances are due
    instances.py         new: a new instance built from its template
    assignment.py        who a task may be assigned to, and now who a new instance goes to
    changes.py           what the local copy and the template database publish
    duration.py          lengths of time in calendar terms
    config.py            the settings in the config file
    ports.py             the seams between modules, now with the reactor's ports
  codec/                 iCalendar text of one object to a task, and back
  store/                 the only module that talks to CalDAV
  state/                 the local copy of every task
    local_copy.py        every list and its tasks; now says when a sync pass ended and gives every held task
  sources/               what decides when the local copy syncs
  reactor/               new: what calcify does when tasks change and templates are edited
    reactor.py           follows the local copy and the templates, and keeps the checkpoint
    happened.py          what happened to a task, as far as the reactor cares
    steps.py             the one failure rule: which writes wait and are tried again, and which are dropped
    actions.py           what a trigger's actions and a template edit write, and what un-completing deletes
    follow_ups.py        the follow-ups calcify wrote, and whether anybody touched them since
  db/                    SQLite: members, sessions, templates and the checkpoint
    schema.py            opens the file and migrates the schema
    database.py          members, sessions, and now templates and the reactor's checkpoint
    template_encoding.py new: the JSON a template is stored as
    reactor_ports.py     new: the reactor's definitions and checkpoint over the database
    identity.py          who signed in, and the member id and name made from it
  api/                   the HTTP API
    templates.py         the template routes: create, change, delete and start
    template_bodies.py   new: template request bodies as model objects, with the ids they name checked
    template_catalog.py  new: template changes, made in the database and then told to the subscribers
    schemas.py           request and response bodies, now with the template shapes
    wire.py              the model as it goes on the wire, now with templates
    events.py            the event stream, now with template events
    refusals.py          the status code for each way a task or template request is refused
    tasks.py             task mutations; history is still a stub
    (auth.py, provider.py, sign_in_cookie.py, session.py, context.py, members.py, membership.py: as in phase 2)
tests/                   unit and integration tests
  reactor/               new: the reactor, its steps, actions, un-completing and template edits
  support/
    calcify_process.py   new: calcify run as a subprocess, and what a test reads of it while it runs
    chores.py            new: the dishwasher example
    outage.py            new: an outage of the CalDAV server, as calcify sees it
  test_chores.py         new: chores across a stop, a restart and an outage
  test_api_templates.py, test_api_instances.py, test_api_template_catalog.py   new: the template routes
  test_pattern.py, test_schedules.py, test_instances.py   new: schedules and new instances
phase_tests/
  test_phase_3.py        new: the phase 3 test
```

## Decisions recorded by triage

All are in `docs/decisions/phase-3/`, one file per epic and one for the phase.
Every item below is marked "decided by triage, 2026-12-30" in its file. The
contract epic (`calcify-skx.1`) has no decisions file. Deferred items are
listed under [Deferred findings](#deferred-findings).

### Phase and phase test (`calcify-skx.md`)

- Accepted: a template edit that changes both the copied fields and the schedule reaches each open instance as one write. Step 10 of the phase test requires it, and E3.7 builds to it. (decided by triage)
- `lines_by_uid` in `tests/support/caldav_client.py` reads a calendar with one `calendar-query` REPORT. (decided by triage)
- Steps 6 and 13 of the phase test check that E1 is still on the server with an explicit `assert`. (decided by triage)
- The comment on the Stalwart rate limits says that a phase test polls with calcify's account. (decided by triage)
- Rule: a check in a phase test is an `assert` with the thing checked in view. (decided by triage)

### E3.2 Templates in the database (`calcify-skx.2.md`)

- Accepted: `_stream` in `api/events.py` spells out one read block per source and shares no helper between them. (decided by triage)
- Accepted: `_alarm` in `api/template_bodies.py` repeats the one-line conversion in `api/tasks.py`. (decided by triage)
- The literal-JSON tests in `tests/db/test_templates.py` pin the whole stored format: every kind of every union and every key of an update's changes. (decided by triage)
- `Database.remove_template` decodes the row inside the transaction that deletes it, so an unreadable row raises and stays. (decided by triage)
- `_stream` takes the encoded snapshot and the `_Subscribed` value whole. (decided by triage)
- The `run` fixture in `tests/test_api_templates.py` creates its client with `trust_env=False`. (decided by triage)
- Rule: a test that claims to pin a stored or wire format is checked against every union member and every key. (decided by triage)

### E3.3 Schedules (`calcify-skx.3.md`)

- `tests/test_pattern.py` pins both sides of the limit of every row of the number table in `model/pattern.py`. (decided by triage)
- Every number in a pattern is read by one function, and text that is not a number is refused with a message that names the part. (decided by triage)
- `next_due` and `first_due` raise `OverflowError` when the due date can't be expressed before the year 10000; it is not turned into `None`. (decided by triage)
- Rule: a refusal raised in `calcify.model` carries a message written for the value at fault. (decided by triage)

### E3.4 Reactor (`calcify-skx.4.md`)

- Accepted: story 4.3 has no reactor-level test of giving up after `MAX_TRIES`; story 4.4's criterion 8 has it. (decided by triage)
- The test of the order of the actions completes the instance at a time that differs from the fake clock. (decided by triage)
- `test_a_write_is_not_tried_again_once_its_completion_is_gone` runs for a completion with a time and for one without. (decided by triage)
- `Reopened` carries `template_id: TemplateId`, as `Completed` does. (decided by triage)
- The log line for a change that could not be handled names the kind of change and the task's UID, not the change's repr. (decided by triage)
- The catching-up tests run with the fake clock well after both the checkpoint and the completions. (decided by triage)
- A checkpoint save that fails at a `SyncFinished` is caught and logged there; the checkpoint in use moves only after a save that worked. (decided by triage)
- Rule: a test of a rule that picks between two sources of a value gives the two sources different values. (decided by triage)
- Rule: a log line in `calcify.reactor` names a task by its UID and never prints a `Task`. (decided by triage)

### E3.5 Actions (`calcify-skx.5.md`)

- Accepted: `RefusingStore.create` in `tests/reactor/test_actions.py` records `'create'` in `writes` before it raises. (decided by triage)
- `test_an_update_reaches_what_was_created_before_it` puts its two creates in different lists and asserts which list holds the renamed instance. (decided by triage)
- Every test in `tests/test_startup.py` that completes a chore on a first start waits for a saved checkpoint first. (decided by triage)
- `test_completing_a_chore_creates_its_follow_ups_once` waits for a later checkpoint before it compares the UIDs on the server. (decided by triage)
- Rule: in a test that runs calcify as a process, the signal that the reactor is following changes, or has handled one, is the saved checkpoint. (decided by triage)

### E3.6 Built-in rules (`calcify-skx.6.md`)

- `TaskActions._delete` ends quietly, with one info line, when the follow-up is already gone, whether the store raises `Conflict` or `State` raises `NotFound`. (decided by triage)
- The move case of `test_a_follow_up_that_was_touched_stays` gives the moved task the ETag it had before the move. (decided by triage)
- `FollowUps.untouched` is named `completion_if_untouched`. (decided by triage)
- Rule: a reactor test that shows a follow-up is kept because it is in another list gives the moved task an unchanged ETag. (decided by triage)

### E3.7 Template edits reach open instances (`calcify-skx.7.md`)

- Accepted: a write to an open instance ends, with no write and no warning, when the copy holds the instance's UID nowhere, also after an incomplete sync pass. See [Design gaps](#design-gaps-reviewers-noted). (decided by triage)
- Accepted: when several other lists hold the UID, the first in the order of the copy is changed. See [Design gaps](#design-gaps-reviewers-noted). (decided by triage)
- The test of an instance that a waiting Update leaves alone is two tests, not one with a branch on a `moved` parameter. (decided by triage)
- In `tests/reactor/test_applying_edits.py`, the helper that adds the template whose Update sets `priority=5` is named for the priority. (decided by triage)
- A start that fails is tested once, by `test_a_start_that_fails_raises_the_error_and_leaves_nothing_running`. (decided by triage)
- `test_what_writes_nothing` takes the `TemplateChange` itself as its parameter. (decided by triage)

### E3.8 Start a template (`calcify-skx.8.md`)

- Every case of `test_what_the_body_names_is_used` in `tests/test_api_instances.py` has a readable id. (decided by triage)

### E3.10 Chore scenarios end to end (`calcify-skx.9.md`)

- Accepted: four helpers stay in `tests/test_chores.py`, since only that module calls them. (decided by triage)
- A test that waits for the reactor calls `wait_for_checkpoint_after(settings)` with no time, unless the wait is for a moment read from the server. (decided by triage)
- In `test_a_stop_between_the_two_creates_leaves_one_follow_up_of_each`, the number of follow-ups at the stop is written as a number. (decided by triage)
- The predicate that `Outage` takes is named `is_try`, and its docstring says when the outage begins. (decided by triage)
- Rule: `tests/test_chores.py` has one idiom for "a later checkpoint is saved": `wait_for_checkpoint_after`. (decided by triage)

## Escalations

One, at planning. No story was escalated during implementation or review.

| What | Reason | Bead | Outcome |
|---|---|---|---|
| The plan saves one checkpoint time in the database | Design 3.1 said the database holds only definitions and accounts, and 5.6 said no record of fired actions is needed. A design change is discussed with Dan first | `calcify-skx` (notes) | Dan agreed on 2026-12-30. Design 3.1 and 5.6 changed in `c0be1e3` |
| Un-completing an instance completed before the last restart deletes nothing | Design 6.7 deletes the untouched follow-ups, and the plan keeps the ETags in memory only | `calcify-skx` (notes) | Dan accepted the limit on 2026-12-30. Design 6.7 says so, in `c0be1e3`. E3.10 tests it |

Neither has a bead of its own: both are recorded in the notes of the phase
epic and in section 5 of the phase plan.

## Design gaps reviewers noted

| Story | Gap | Where it went |
|---|---|---|
| Phase test (`calcify-skx.10`) | Step 10 requires a title and schedule edit to reach an instance as one write; phase plan 1.4 and 1.5 do not say how many writes a combined edit makes | Accepted by triage as the rule, in `calcify-skx.md`. E3.7 built to it. No bead |
| 5.2 | A waiting update is lost if its instance moves to another list before the retry | Deferred to `calcify-5p2`. Story 7.1 did it, and the gate closed the bead |
| 7.1 | A moved instance loses its update silently when the copy had not seen the move and the next pass can't sync its new list | Accepted as is by triage, in `calcify-skx.7.md`: a known limit of the same kind as section 5 of the epic plan. No bead |
| 7.1 | Which other list is used is arbitrary when several hold the UID | Accepted as is by triage, in `calcify-skx.7.md`: one UID in several lists is already a fault of another client. No bead |

## Deferred findings

Found by `bd list --label phase:3`, by `discovered-from` links into
`calcify-skx`, and by reading the open beads created on 2026-12-30.

| Bead | Found in | Finding | What the tidy changed |
|---|---|---|---|
| `calcify-5p2` | 5.2 | A waiting update is lost if its instance moves to another list | Closed as done by `calcify-skx.7.1`: `TaskActions._change_instance` in `src/calcify/reactor/actions.py` looks the instance up by UID in every list on each try, for an Update and for a template edit. `test_an_update_follows_its_instance_to_another_list` covers a failed write, a move and the retry. Label and link were already there |
| `calcify-9k3` | 7.2 | The five fields an instance copies from its template are named in three places: `new_instance` in `model/instances.py`, and `_copied_fields` and `TaskActions._rewrite` in `reactor/actions.py` | Left alone, open, P3. The three lists are still on main. Label and link were already there |
| `calcify-vzv` | the phase (`calcify-skx`) | Cut the Stalwart test time before phase 4 | Left alone, open, P2. Not a review finding: it was filed during the run. The gate's full Stalwart run took 574 s against the 590 s limit the bead names. Label and link were already there |
| `calcify-ilu` | phase 2 follow-ups (`calcify-3my`) | Template titles accept a blank summary | Label `phase:3` added (it keeps `phase:2`). Closed as done by `calcify-skx.1.1`: `TemplateCreate.summary` and `TemplatePatch.summary` are `TemplateSummary` in `src/calcify/api/schemas.py`, and `tests/test_api_templates.py` checks the 422 on both routes. Phase plan 1.6 says the contract settles it. Its link to `calcify-3my` was left as it is |

One deferred item never had a bead. The phase decisions file deferred
checking whether Stalwart's per-account request limit can stay on in tests.
Story 7.3 did it in `5379eb6`: `tests/support/stalwart.py` now turns off only
the limit for requests without credentials.

Open beads from earlier phases that are not part of this phase: `calcify-fua`,
`calcify-hm1` and `calcify-avp`.

## Phase test

On main at `d25da47`, after `git pull` and `uv sync --locked`:

```
uv run pytest phase_tests/test_phase_3.py --runxfail
1 passed in 96.13s
```

The full suite on Radicale, also at `d25da47`:

```
uv run pytest
1993 passed in 229.08s
```

## Stalwart run

The breakdown (section 7, item 4) runs Radicale and Stalwart on every pull
request and every push to main, as two jobs of
`.github/workflows/test.yml`. Both jobs, and the lint workflow, passed on main
at `d25da47`.

The gate also ran the two commands `.claude/review-loop.md` gives, locally in
Docker, on main at `d25da47`:

```
uv run pytest phase_tests --caldav-server=stalwart --runxfail
17 passed in 171.32s

uv run pytest --caldav-server=stalwart
1993 passed in 574.54s
```

The first command runs everything in `phase_tests/`, which includes
`test_phase_3.py`.

The run left no containers or volumes behind: `docker ps -a` and
`docker volume ls` showed the same counts before and after (7 and 47).

## Beads at the gate

Child epics `calcify-skx.1` to `calcify-skx.9` are closed, since every story
under them is closed. `calcify-skx` is left open for Dan.
