# Calcify implementation breakdown

Date: 2026-12-29
Status: agreed. Phases and epics are loaded into beads.

## 1. Purpose

This proposes how to build calcify as described in [CalDAV as calcify's storage
layer](2026-11-21-caldav-storage.md): five phases (0 to 4), four swim lanes, and
the epics, stories and tasks inside them. Dan agreed it on 2026-12-29, and its
phases and epics are loaded into beads. On 2026-12-30 the old phase 5 was
folded into phase 4 as E4.4.

Terms used throughout:

- **Phase.** A milestone defined by an automated phase test. Phases run in
  order; work inside one runs in parallel.
- **Swim lane.** A track of work that owns a set of modules, so two lanes can
  work at once without editing the same files.
- **Epic.** A user-visible capability inside one phase, numbered by phase (E2.1
  is the first epic of phase 2).
- **Story.** A slice of an epic that one pull request delivers, with its tests.
- **Task.** A step inside a story, small enough to list but not worth its own
  PR.

Starting point: main has the FastAPI scaffold, typed API stubs that raise
`NotImplementedError`, tests per route, CI (lint, type check, tests) and beads.
Nothing talks to CalDAV yet, and there is no front end.

## 2. Phases

Each phase ends with something usable at home, so a bad assumption surfaces
before the next phase builds on it. Phase 0 runs alongside phase 1, because the
skeleton can be built against a local Radicale while the Stalwart checks
happen.

| Phase | Goal | Phase test (automated, runs in CI) |
| --- | --- | --- |
| 0. Prove storage | Answer the untested risks in design section 11 against Stalwart and Apple Reminders | The exception: a check script against Stalwart, plus a written record of the checks done on a phone. It gates design changes, not code |
| 1. Live read-only state | Calcify syncs every list into the local copy and streams it | A member signs in through the test identity provider and opens `/events`; the snapshot holds every open task. A task changed by a direct CalDAV write, standing in for Reminders, arrives on the stream within one poll |
| 2. Shared to-do list | One-off tasks can be created, edited, completed, reopened, deleted, assigned and claimed through the API | Two members create, edit, assign, claim, complete, reopen and delete tasks. A stale `PATCH` after a direct CalDAV edit returns 412, and the CalDAV server ends up holding exactly the expected tasks |
| 3. Chores | Templates, schedules, the completed trigger, Create and Update actions, rotation, and the un-complete and delete rules | Completing "Start dishwasher" by a direct CalDAV write creates both follow-ups with the right due dates and assignees. Rotation cycles. A restart mid-trigger or a repeated poll creates no duplicate. Un-completing removes untouched follow-ups |
| 4. Overdue, history and faster change notices | Postpone, skip and history, and a JMAP push change source for Stalwart. Packaging and deployment are planned later | Postpone, skip, and a history that returns the whole chain across lists. Against a Stalwart container, a CalDAV change reaches `/events` through JMAP push faster than the poll |
| 5. Server features for the web client | What the web client's wireframes need and the server lacks: task states, due-after windows, assignment and history owned by the chore, edits that reach open tasks by choice, a finished-tasks call, and hosting under `/api` | A task is started, blocked with a reason, unblocked back to to do, skipped and un-skipped. A chore on the 10th with a week's window is due the 17th, and a chore on the 31st lands on the last day of a short month. "Do one now" on a stopped chore leaves it stopped. An edit changes the open task only when asked. The finished-tasks call returns today's completed tasks and one chore's history. Every call answers under `/api`, and `/` serves the app's index page |

Phase tests live in their own suite and run in CI against the CalDAV test
server, driving calcify only through its HTTP API. A phase is done when its
test passes. The workflow then stops so you can review the structure of the
code before the next phase builds on it.

There is no front end in this plan. Phases are judged by API tests alone, and
the web client gets its own plan once its design is done. Phase 5 is the last
server phase before that plan: it came from comparing the client's wireframes
with the server on 2026-12-31.

Risks 3 and 4 (clients purging completed tasks, completed instances piling up)
can only be answered by months of use, so they are watched from phase 3 onward
rather than gating a phase.

## 3. Swim lanes

The lanes follow the module diagram in design section 8, so each lane edits its
own files. The one shared surface is `calcify.model`: its types are agreed at
the start of each phase and changed only by the Domain lane.

| Lane | Owns | Main work |
| --- | --- | --- |
| Storage | `store`, `codec`, `state`, `sources` | Talking to CalDAV, the local copy, the single write path, change sources |
| Domain | `model`, `reactor` | Task and template types, schedules, actions, the trigger and built-in rules. Pure logic, tested without I/O |
| Server | `api`, `db`, `app` | Routes, the event stream, sign-in and sessions, the database, config and startup |
| Ops | tests, CI, tooling | Phase tests, Stalwart and Reminders checks, the CalDAV test server in CI |

A phase usually starts with a short contract story, where the lanes agree the
model types and the event and route shapes for that phase. After that, each
lane can work against fakes of the others.

## 4. Epics, stories and tasks

Each epic names its lane. Stories are the bullets, and each is meant to be one
pull request; the indented lines under a story are its tasks. Section numbers
in brackets point into the design doc.

Every phase from 1 on also opens with a phase-test story in the Ops lane. It
writes the phase test from section 2 first, and the test fails until the phase
is done.

### Phase 0: Prove storage

**E0.1 Stalwart CalDAV checks** (Ops)

- A throwaway check script against Stalwart with an app password, kept out of
  the package.
  - Discover lists; create, read, edit and delete a VTODO carrying the three
    `X-CALCIFY-*` properties.
  - Confirm a sync token returns only changed tasks, and what happens when a
    token expires.
  - Confirm `If-Match` returns 412 on a stale ETag and `If-None-Match: *`
    refuses a second create.
  - Round-trip an all-day `DUE` and a timed one with a timezone.
- No script was written. The test suite has run against Stalwart on every push
  since phase 2 and covers each check: see section 10.1 of the storage design.

**E0.2 Apple Reminders checks** (Ops, needs your phone)

- Edit, complete, un-complete and delete a calcify-written task in Reminders,
  then read it back.
  - Do the `X-CALCIFY-*` properties survive each change? [11, risk 2]
  - What does Reminders write for a due time: `DUE`, a `VALARM`, or both? [11,
    risk 6]
  - Does deleting in Reminders delete the object or mark it cancelled?

**E0.3 JMAP push check** (Ops)

- Hold Stalwart's JMAP event stream open with an app password and change a task
  over CalDAV; confirm a change is announced for tasks. [11, risk 5]
- Answered by reading Stalwart's source at v1.2.2: it is announced. The app
  password is checked by E4.4's tests instead.

**E0.4 Write up results** (Ops)

- Add results to design sections 10 and 11, and file a bead for any design
  change they force.

### Phase 1: Live read-only view

**E1.1 Phase contract** (Domain)

- Model types for task, list and member, and the `snapshot`, `task.upserted`
  and `task.removed` payloads, reconciled with the stubs already in
  `api/schemas.py`.

**E1.2 Codec** (Storage)

- VTODO to task and back for every native field in [4.1] and the calcify
  properties in [4.2].
  - Keep every property calcify doesn't understand, byte for byte, when writing
    a task back [tenet 2].
  - All-day versus timed `DUE` and `DTSTART`, with timezones.
  - Round-trip tests from sample VTODOs, including ones captured from Reminders
    in E0.2.

**E1.3 CalDAV store and sync** (Storage)

- Config file loading: CalDAV URL, credentials, lists to exclude.
- Async CalDAV client: list discovery and a full load of every task in each
  list.
- Incremental sync with sync tokens per list, falling back to a full reload
  when a token is refused. [3]

**E1.4 Local copy and change feed** (Storage)

- The in-memory copy keyed by list and UID, with ETags, publishing each change
  to subscribers.
- The change source interface and its polling implementation, every 30 to 60
  seconds. [3]

**E1.5 CalDAV test server** (Ops)

- A real CalDAV server (Radicale to start) as a CI service and a pytest
  fixture, plus an in-memory fake store for fast unit tests.

**E1.6 OIDC sign-in** (Server)

- SQLite database with migrations: members and sessions tables.
- Sign-in through OIDC only, using Authlib. A member is created the first time
  someone signs in, from the identity provider's claims. `GET /me` and `POST
  /auth/logout`. [6.9, 7.3]
- Session cookie: `HttpOnly`, `SameSite=Strict`, required on every route. [7.4]
- A small test identity provider in CI, so phase tests can sign in.

**E1.7 Event stream** (Server)

- `GET /events`: a snapshot on every connect, then `task.*` events from the
  change feed, and a keep-alive every 20 seconds. [7.1]

**E1.8 Startup wiring** (Server)

- App startup loads config, runs the first full sync, starts the change source,
  and stops cleanly.

## 5. Dependencies and parallel work

The chain from the codec to the write path to the reactor gates every phase, so
the Storage lane should start first and stay staffed. Everything else can run
beside it against fakes, and each phase test is written before the phase's
code.

![The storage chain is the critical path through phase 3](images/implementation-breakdown-lanes.png)

The critical path is E1.1, E1.2, E1.3, E1.4 and E1.7 (the first live view),
then E2.1 (writes), then E3.4 and E3.5 (the reactor and actions). Other
dependencies worth naming:

- E1.5 Test server should land before E1.3, so sync is tested against a real
  CalDAV server from its first PR.
- E3.5 Actions needs E3.3 Schedules for due dates, and E3.10 needs everything
  in phase 3.
- E4.4 JMAP push depended on the result of E0.3. Stalwart's source shows it
  announces task changes, so E4.4 goes ahead.
- In phase 5, E5.2 Hosting and E5.3 Task states come first, because the
  client's first screen needs them. E5.4, E5.5 and E5.6 all change the
  template, so they run in that order and not side by side.

## 6. Implementation workflow

Each phase runs as one workflow. It plans and refutes first, then runs your
implement-review loop on each story, then takes each PR to green CI and merges
it. It ends with a phase report and waits for you.

### 6.1 Stages

1. **Plan.** A planner reads the design doc, this breakdown and the phase's
   epics. It writes the phase plan: the contract (model types, route and event
   shapes), stories with acceptance criteria, which stories stack on which, and
   the phase test.
2. **Refute.** A fresh agent with no stake in the plan attacks it. Does it
   contradict the design, leave a design section uncovered, cross lane
   boundaries, include criteria no test can check, or build more than the phase
   needs? The planner revises, for up to two rounds. A finding that would
   change the design stops the workflow for you, since design changes are
   discussed first.
3. **Load beads.** The phase's stories become beads under its epics, with
   blocks links and lane labels, so `bd ready` gives the order. Phases and
   epics are loaded up front; each phase's plan loads its stories.
4. **Implement and review each story.** This is your loop, adapted for calcify
   (6.2): implementer, then senior reviewer by your rubric, then triage, then
   rework, until it is approved, settled by triage, or escalated. Lanes run in
   parallel; within a lane, stories run in order, each stacked on the last.
5. **PR and CI to green.** Push the story's branch and open a PR on top of the
   previous story in its stack. Failing checks go back to the implementer,
   which re-runs only what failed. Once green, merge in stack order with a
   merge commit, retarget the next PR, and close the bead. Three red CI rounds
   on one story escalate it.
6. **Phase gate.** The phase test passes on main. The workflow writes a phase
   report: what was built, how the modules are laid out, the decisions triage
   recorded, and anything escalated. Then it stops until you say go.

An escalation stops only its own story and the stories stacked on it. Other
lanes keep going.

### 6.2 Changes to your loop for calcify

| Area | Your loop today | For calcify |
| --- | --- | --- |
| Task source | Jira key | Bead id, with the story's acceptance criteria |
| Language and checks | Go and TypeScript; jest and go test | Python: pytest on named files, ruff and basedpyright on changed files, full CI gates once at the end |
| Branches | `dmarchese/<ticket>-<slug>` | `claude/<bead>-<slug>` |
| Pushing | Never | The loop still never pushes; stage 5 pushes after approval |
| Commit trailers | No AI attribution | Calcify's required `AI-Attribution` and `Co-Authored-By` trailers |
| Rubric | Backend smells, Go and TS wording | Kept whole, with Python wording: `None` instead of `NULL`, parse into Pydantic models at the edge |
| Decisions file | Asked for on each run | One per phase, committed at `docs/decisions/phase-N.md` |
| Installation | Personal skill and agents in `~/.claude` | A generic version (any language, beads as tracker) in `~/.claude on` the home box, plus a per-repo config in calcify (for example \`.claude/review-loop.md\`) holding check commands, commit trailers and the decisions-file location |

## 7. Decisions

Agreed with Dan on 2026-12-29. Items 1 to 3 also need short additions to the
design doc.

1. **Sign-in and members.** OIDC only for now; passwords may come later. A
   member is created on first sign-in and identified by the provider's `sub`
   claim. The config file names the admin, who gets routes to list, rename and
   remove members.
2. **Calendar schedules.** A template stores an RRULE-style string in the
   database, computed with an existing library. It is never written to CalDAV.
3. **Rotation.** The next member is derived from the previous instance's
   assignee, so nothing new is stored. A manual reassignment changes who is
   next.
4. **CalDAV server in CI.** Radicale and Stalwart on every PR and every push
   to main, as two jobs. Changed on 2026-12-29: a Stalwart run only at the
   phase gate let a Stalwart-only failure reach main in phase 1.
5. **Phase 0 timing.** It runs alongside phase 1.
6. **Where the workflow runs.** On the home box, in the calcify checkout,
   pushing branches to GitHub.
7. **Installing the loop.** A generic loop in `~/.claude` on the home box, with
   calcify's settings in a per-repo config file.
8. **Models.** Sonnet implements, Opus reviews and plans, Fable triages and
   refutes.
9. **Deployment.** Not planned yet.

### Phase 2: Shared to-do list

**E2.1 Write path** (Storage)

- Create, update and delete through the local copy: `If-None-Match: *` on
  create, `If-Match` on change, the copy updated as soon as the server accepts.
  [7.2]
- A stale ETag surfaces as a conflict; calcify's own retries re-read and
  reapply. [5.7]

**E2.2 Task mutations** (Server)

- `POST /lists/{list}/tasks`, `PATCH`, `/complete`, `/reopen` and `DELETE` on
  one-off tasks, with 412 on a stale ETag. Completing and reopening run nothing
  yet. [7.2]

**E2.3 Members** (Server)

- Admin routes to list, rename and remove members, and `member.*` events.
  Members come into being by signing in, so there is no create route.
- The epic adds these routes to the API tables in design section 7.

**E2.4 Assignment and claiming** (Domain, Server)

- Read and write `X-CALCIFY-ASSIGNEE`; show an unknown member as unknown. [3.1,
  6.3]
- Claiming is a `PATCH` that sets yourself as assignee.

**E2.5 List changes** (Storage)

- Rediscover lists on each sync, and send `list.upserted` and `list.removed`.

### Phase 3: Chores

**E3.1 Phase contract** (Domain)

- Model types for template, schedule, action and assignment rule, and the
  template routes and events.

**E3.2 Templates in the database** (Server)

- Templates table and migration; `POST`, `PATCH` and `DELETE /templates`;
  `template.*` events and templates in the snapshot. [5.1, 7.2]

**E3.3 Schedules** (Domain)

- Next due date for calendar, after-completion and no schedule, in days by
  default with an optional time. [5.4]
- How a person writes a calendar pattern is still open (see open questions).

**E3.4 Reactor** (Domain)

- Work out what happened to a task by comparing a change with the local copy:
  created, edited, completed, reopened, cancelled or deleted. [3]
- On completion, run the template's actions in order. Completing through the
  API runs them at once. [5.2]

**E3.5 Actions** (Domain, Storage)

- Create: target template, due date from its schedule or an offset, list,
  assignee, `X-CALCIFY-PREV`, and a UID derived from instance, action and
  completion time, created with `If-None-Match: *`. [5.3, 5.6]
- Update: change fields on a template's open instances.
- Rotation: the next member after the previous instance's assignee. [6.3]

**E3.6 Built-in rules** (Domain)

- Un-completing deletes the follow-ups that completion created, each with the
  ETag calcify wrote. Reopening through the API runs the rule at once. [6.7,
  7.2]
- Deleting or cancelling an open instance creates nothing; a template with no
  open instance shows as not running.

**E3.7 Template edits reach open instances** (Domain, Storage)

- Rewrite open instances' fields and due dates when a template changes, unless
  its setting opts out. [6.6]

**E3.8 Start a template** (Server)

- `POST /templates/{id}/instances` creates a fresh instance with a random UUID.
  [7.2]

**E3.10 Chore scenarios end to end** (Ops)

- The dishwasher example [6.2] against the CI CalDAV server, completing by a
  direct CalDAV write as another client would.
- Restart between the two writes of an action, and repeat the same poll twice:
  no duplicate instance.
- Un-complete after a follow-up was edited: the edited one is kept.

### Phase 4: Overdue, history and faster change notices

**E4.1 Postpone** (Domain, Server)

- `POST .../postpone` moves the due date. It never changes the template's
  schedule. [6.4]

**E4.2 Skip** (Domain, Server)

- `POST .../skip` creates the next instance first, with its derived UID, then
  cancels the open one. [5.7, 6.4]

**E4.3 History** (Server)

- `GET .../history` walks `X-CALCIFY-PREV` back through the local copy across
  lists, newest first. [6.5]

**E4.4 JMAP push source** (Storage)

- A second change source on Stalwart's JMAP event stream, with a slow poll kept
  on as a safety net. An announcement says only that calendar data changed for
  an account, so calcify syncs when one arrives. The tests cover a change in a
  shared list reaching each member. [3; 11, risk 5]

### Phase 5: Server features for the web client

Four known bugs are fixed inside the epics that own them, and each is named
there by its bead.

**E5.1 Phase contract** (Domain, Server)

- Model types and API shapes for the task state and blocked reason, the due
  rule, the weekend rule, the assignee rule on the template, and the one-time
  marker. Stubs for the new routes. [4.2, 5.1, 7.2, 7.3]

**E5.2 Hosting the web app** (Server)

- Every API route moves under `/api`; sign-in stays under `/auth`. [7]
- The built front end is served at `/`, and unknown paths return its index
  page. [7.4]
- A failed sign-in lands on a plain page, not a JSON error (`calcify-g9w`).
  [7.4]
- The config says which lists calcify manages; the stream carries only those.
  [3.2, 7.1]
- The snapshot carries the household's timezone, and `GET /me` says whether
  the member is the admin. [7.1, 7.3]

**E5.3 Task states** (Storage, Domain, Server)

- `X-CALCIFY-STATE` for in progress and blocked, with the reason in `COMMENT`.
  `STATUS:IN-PROCESS` is read as open and never written. [4.1, 4.2, 6.10]
- Start, block, unblock and back to to do through `PATCH`. Unblocking returns
  the task to to do. [6.10, 7.2]
- `POST .../unskip` takes a skip back, and skip returns the instance it
  created. [6.4, 7.2]

**E5.4 Chores own their turns and history** (Domain, Server)

- The assignee rule moves from the Create action to the template, with a
  migration. A rotation counts from the template's newest instance. [5.1, 5.3,
  6.3]
- "Do one now": a one-time instance whose completion or skip runs no actions,
  so a stopped chore stays stopped (`calcify-ec8`). [5.2, 6.7]
- `GET /tasks/finished`, by time and optionally by template. [6.5, 7.3]

**E5.5 Deadlines and schedules** (Domain)

- The due rule: same day, a window of days or weeks, or no deadline. [5.4]
- Which point comes next, counted from the later of the completion day and
  the due date less the window. [5.4]
- Calendar details: short months fall back to the last day (`calcify-1pp`),
  the weekend rule, and a first date that is set when the chore is started.
  Months in an after-completion schedule. [5.4]
- Postponing a task due at a time of day keeps the time (`calcify-bfd`). [6.4]

**E5.6 Editing a live chore** (Domain, Server)

- Each `PATCH /templates/{id}` says whether to change the open instances too,
  including their assignee. The template's own setting for this goes away.
  [6.6]
- `POST /schedules/preview` returns the next dates a schedule would give.
  [6.6, 7.3]
