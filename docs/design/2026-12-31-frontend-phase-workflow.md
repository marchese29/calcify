# Front-end phase workflow

Date: 2026-12-31

Status: agreed in discussion. Sections 3 to 5 are written as a workflow
script that has not been run yet (section 7, item 2).

## 1. Purpose

This is how calcify's web client gets built: the order of the work, what
happens inside one front-end phase, and which review loop each story goes
through. It extends the phase workflow the server was built with
(`.claude/workflows/phase.js`; see the implementation breakdown, section 6).
Items marked **new** are not in that workflow today.

The client is TypeScript, React and Vite. Its screens come from the wireframe
boards, "Calcify front end wireframes".

## 2. Order of the work

| Step | What | State |
| --- | --- | --- |
| 1. Gap analysis | Compare every wireframe board with what the server can do | Done 2026-12-31 |
| 2. Design update | Dan's answers go into the design doc, which binds every reviewer afterwards | Done 2026-12-31: design sections 3.2, 4 to 7 and 10.2 |
| 3. UI prep | Two lanes, side by side (below) | Server lane running; foundation lane not started |
| 4. Front-end phases | One phase at a time (below) | Not started |

**UI prep, server lane.** The server features the boards need. This is phase 5
of the implementation breakdown, and it runs on the existing phase workflow.

**UI prep, foundation lane.**

- The React, Vite and TypeScript scaffold, and CI jobs that build it and run
  its tests.
- The browser test harness, on Playwright.
- The style file the behaviour reviewer checks screens against.
- A Frontend section in the loop config (`.claude/review-loop.md`): checks,
  how to start the app, where the style file and the boards are.
- A copy of the boards in the repo.
- Test support on the server: a script that loads seed data, and a way to run
  a server with a fixed "today".

**Front-end phases**, in order. Their lanes and epics are in section 8 of the
[implementation breakdown](2026-12-29-implementation-breakdown.md):

1. Phase 6: Dashboard, run alone
2. Phase 7: Acting on tasks, and the chore screens
3. Phase 8: Making and editing

## 3. Inside one front-end phase

| Stage | What happens |
| --- | --- |
| Preflight | The main checkout is clean and on the default branch. Picks up plans, stories and branches from an earlier run |
| Phase plan | Opus plans, then refutes. What the phase delivers and the order of its epics. The phase test in words, split by epic: what a person does in the browser and what they see, using what that epic delivers. **New:** which boards the phase covers. **New:** a check that the server already supports everything those boards show; if not, the phase stops before any story starts |
| Epic plans | Plan, refute, load stories. **New:** every story is tagged with its loop, its boards and its screen sizes. **New:** every epic's plan ends with one browser test story: light loop, last in the stack, a Playwright test for that epic's part of the phase test. The refuter checks it covers that part. The workflow adds the story if the plan left it out |
| Stories | Up to 5 at once. Each goes through one of four loops (section 4). **New:** the backend and frontend routes; the workflow knows only light and full today |
| Ship | Stacked pull request, CI to green, merge. CI fixes run on Opus. **New:** CI also builds the front end and runs the browser tests |
| Duo sweep | **New.** One pass over the whole phase at the four Duo sizes by the behaviour reviewer. Findings become light or frontend stories |
| Gate | Stops for Dan (below) |

Asking Dan does not end the run (added after phase 6).

- **At plan time.** The refuter of the phase plan and of each epic plan lists
  the choices only Dan can make. They go to him in one batch before any of
  that plan's stories starts. With no answer in 4 hours the plan takes each
  recommendation and lists it under "Assumed without Dan"; the gate report
  repeats those first.
- **At an escalation.** A story whose loop escalates waits up to 4 hours for
  Dan's answer, then starts its loop again with the answer in its task, at
  most twice. The stories stacked on it wait with it; the rest of the run
  goes on. With no answer it stops as before.
- **How.** The question is written to
  `.worktrees/.answers/frontend-phase-<N>/<bead id>.question.md` and Dan gets
  a push notification. The session that started the run writes his answer to
  `<bead id>.md` beside it. A first line of `STOP` leaves it stopped.

Two more checks came out of phase 6. The server check also walks the phase as
a person would, for what no board draws. A frontend story approved without a
final review has its screenshots taken again after the last rework.

The gate has two parts.

- **Machine check.** The whole browser suite passes on `main`, against a real
  server with seed data, and every epic of the phase has its browser test
  merged. Each of those tests waits on what the screen shows, never on a
  timer: the gate reads their source to check.
- **Dan's look check.** **New.** Dan looks over the screenshot packs. How
  often depends on how much he trusts the loop: every phase at first.
  Anything he rejects is written into the style file, so reviewers catch it
  next time. The phase epic stays open until Dan says go.

## 4. The four loops

| Loop | For | Who | Shape |
| --- | --- | --- | --- |
| light | Mostly the same for server and front end: config-like changes, one-liners, and test-only PRs such as an epic's browser test | Implementer (Sonnet), one reviewer (Opus) | One plain review, up to two reworks. Hands over to full if the change turns out bigger |
| full | Plumbing and scaffolding code, and test infrastructure | Implementer (Sonnet), senior reviewer (Opus), triage (Fable) | Review against Dan's rubric. Triage decides each finding. Rework until approved or escalated |
| backend | Server behaviour | Implementer, test author, senior reviewer, test reviewer, triage | Code first. A separate author writes the unit tests. Code and tests are then reviewed side by side |
| frontend | Screens and interactions | The backend loop's roles, plus one behaviour reviewer per screen size | As backend. Each behaviour reviewer runs the app against a real server and compares it with the boards and the style file |

- The frontend loop ends with local commits and a screenshot pack. It never
  changes the server: it escalates. It writes no browser tests.
- Browser tests are written by hand-rolled light-loop stories for now: one
  story at the end of each epic, for what that epic delivered. There is no
  separate test for the phase as a whole. They move to a dedicated skill once
  Dan's primitives plugin has one.
- A browser test story runs only its own new test file locally, by name,
  against a locally started server with seed data and app, until it passes.
  It never runs the whole browser suite locally. CI runs the whole suite on
  the pull request, and the CI-fix step deals with failures there. A test
  that was there before is fixed in the code it caught, not in the test.
- The Duo sweep's stories get no browser test story.
- Phase 5, the server lane, uses only light and full. The server's tests were
  not written with the backend loop, and bringing them up to its bar is a
  separate job.

Where the loops are used in the front-end work:

| Loop | Used for |
| --- | --- |
| light | Loop config, style file edits, the browser test at the end of each epic |
| full | The scaffold, CI jobs, the browser test harness, seed data |
| backend | Server changes found later, once the server's tests meet its bar |
| frontend | Every screen and interaction |

## 5. Screen sizes

| Where | Sizes checked | When |
| --- | --- | --- |
| Every front-end story | iPhone, 393×852 | Always |
| A story whose board has a layout of its own on the Duo | iPhone, plus Duo outer 466×678 and 678×466, and Duo inner 626×890 and 890×626 | The dashboard at all five sizes; the task view's split in Duo landscape; the chore list in Duo landscape |
| Duo sweep | The four Duo sizes | Once per phase, after Ship |

A story gets Duo sizes only when its layout differs there. For everything
else the bar at Duo sizes is that it does not look dumb, and the sweep checks
that.

## 6. Decisions that shape the first client

These came out of the gap analysis and are recorded in the design doc.

- The dashboard shows every open task. Hiding a task until it is nearly due,
  and a "coming up" view, are for later and are the client's business alone.
- Tasks with no deadline get their own group at the bottom.
- One household list on the dashboard.
- Tasks done today come from the finished-tasks call, not the event stream.
- No screen for follow-up rules, no step-by-step task log and no phone alert
  settings.

## 7. Open

1. **Where the style file starts.** Either from the look of the boards, or the
   boards are layout only and the look is set separately.
2. **The workflow itself.** It now exists as
   `.claude/workflows/frontend-phase.js`, beside `phase.js`, which is
   unchanged. It has every new item in sections 3 to 5. It has been
   syntax-checked and walked through with stand-in agents, but never run for
   real. It cannot run until the foundation lane lands, and its preflight
   says so. It still depends on:
   - the Frontend section of `.claude/review-loop.md`: the style file, where
     the copy of the boards is, how to start the server with seed data and
     the app, the base URL, and the command and folder of the browser tests.
     The workflow reads all of these from the config and assumes none;
   - the style file, the copy of the boards and the browser test harness
     themselves, on `main`;
   - CI jobs that build the front end and run the browser tests;
   - the loop config's decisions-file and settled-records entries, which name
     `phase-<N>` folders today. The workflow keeps a front-end phase's plans,
     decisions and report under `frontend-phase-<N>`, so they never meet the
     server's.
