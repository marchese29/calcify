# Phase 4 report: overdue, history and faster change notices

Date: 2026-12-31. Phase epic: `calcify-yjc`. Main at `2a862a0` when the gate ran.

## Summary

- Every story of phase 4 is merged: 14 stories in 14 pull requests (#75 to #88).
- The phase test passes on main against Stalwart: both tests. On Radicale the
  first test passes and `test_jmap_push` is skipped, since only Stalwart has a
  JMAP event stream.
- The full test suite passes on both servers: 2314 passed on Stalwart, and
  2307 passed with 7 skipped on Radicale.
- No story was escalated. Two things were agreed with Dan before the plan was
  written, and one during the run, which is the open bead `calcify-0fv`.
- **`calcify-0fv` is not done, and its text says to do it before the phase 4
  gate is closed.** It adds `GET /status` and reworks `test_jmap_push` so that
  it proves push by observing it instead of by timing.
- Triage deferred 1 finding, `calcify-vu8`. It is still open: no later story
  did it.
- Reviewers noted 1 design gap in the merged stories. Triage accepted it as
  it is.
- A Stalwart test container that this gate did not start was running before
  the gate and is still running: `calcify-test-stalwart-90bb12b3`. See
  [Stalwart run](#stalwart-run).
- `calcify-yjc` stays open until Dan says go.

## What was built

A member can postpone a task to a new due date. The task keeps its place
beside its start date where the start still fits, and the template's schedule
does not move. A member can skip an instance of a chore: calcify creates the
template's next instance, if the template repeats, and then cancels the
skipped one, without running the template's actions. A schedule edit made
after a skip counts from the edit. `GET` on a task's `/history` returns the
chain of earlier instances behind it, across lists.

With `jmap_url` set, calcify holds open Stalwart's JMAP event stream and syncs
when the stream announces a change, so a CalDAV change reaches `/events`
without waiting for the poll. Polling stays as a safety net at 300 seconds,
and goes back to 45 seconds while a pass was incomplete, a reactor step is
waiting, or no stream has proved healthy. The reactor now counts a failed try
towards giving up only when it is at least 30 seconds after the last one that
counted, so a burst of announcements can't use up the tries.

A list that another account owns and shares with calcify's account is not
announced by Stalwart v1.2.2 (phase plan 1.6). The poll notices those changes,
and the README says so beside the new key.

| Unit | What it added | Stories (PR, review) |
|---|---|---|
| Contract (`calcify-yjc.4`) | The postpone body and the `jmap_url` config key | #75, approved |
| Phase test (`calcify-yjc.5`, `calcify-yjc.6`) | The failing test for postpone, skip and history; the failing test for JMAP push, with premise tests of what Stalwart announces | 5 (#77, approved); 6 (#80, approved without final review) |
| E4.1 Postpone (`calcify-yjc.1`) | What a postponed task looks like, worked out in the model; `POST /lists/{list}/tasks/{uid}/postpone` | 1.1 (#76), 1.2 (#79), approved without final review |
| E4.3 History (`calcify-yjc.3`) | `GET /lists/{list}/tasks/{uid}/history` | 3.1 (#78, approved without final review) |
| E4.2 Skip (`calcify-yjc.2`) | The next instance of a skipped task; a schedule edit counted from the edit when the predecessor was skipped; `POST /lists/{list}/tasks/{uid}/skip` | 2.1 (#81), 2.2 (#83), approved; 2.3 (#85, approved without final review) |
| E4.4 JMAP push source (`calcify-zul.1`) | A waiting step's tries counted by time; quick polling while something is wrong; a reader of a JMAP event stream; a change source that syncs on announcements; the push source run beside polling | 1.1 (#82), 1.2 (#84), 1.3 (#86), 1.4 (#87), 1.5 (#88), approved without final review |

"Approved without final review" is the review result the workflow recorded for
10 of the 14 stories.

## Module layout

Lines marked "new" are files added in this phase. The other files that changed
most are `model/instances.py`, `reactor/actions.py`, `model/schedules.py`,
`reactor/steps.py` and `api/tasks.py`.

```
src/calcify/
  app.py                 starts and stops calcify; now also runs the push source beside polling
  config.py              loads the TOML config file, now with jmap_url
  model/                 pure types shared by every module, no I/O
    schedules.py         when instances are due, and now a postponed task
    instances.py         a new instance built from its template, and now the next instance of a skipped one
    config.py            the settings in the config file: jmap_url, and a poll interval of 45 or 300
    ports.py             the seams between modules; the task writer gains sync
  codec/                 iCalendar text of one object to a task, and back (unchanged)
  store/                 the only module that talks to CalDAV (unchanged)
  state/
    local_copy.py        every list and its tasks; now says whether the last sync pass was complete
  sources/               what decides when the local copy syncs
    source.py            the ChangeSource interface (unchanged)
    polling.py           syncs on a timer, and sooner while something is wrong
    jmap_stream.py       new: a JMAP event stream, read over HTTP
    jmap_push.py         new: syncs when the stream announces a change; the stream's timing rules, no HTTP
  reactor/
    steps.py             the one failure rule; a failed try now counts only 30 seconds or more after the last
    reactor.py           follows the local copy and the templates; now says whether a step is waiting
    actions.py           what a trigger's actions and a template edit write; shares its working out with skip through the model
  db/                    SQLite: members, sessions, templates and the checkpoint (unchanged)
  api/                   the HTTP API
    tasks.py             task mutations, now with postpone, skip and history; no stub is left
    skip.py              new: make the next instance of the template, then cancel the task
    history.py           new: the chain of earlier instances behind a task
    context.py           what a route can reach, now with a reader of the local copy
tests/
  sources/
    helpers.py           new: what the tests of the change sources share on the virtual clock
    test_jmap_stream.py, test_jmap_stream_stalwart.py   new: the stream reader, with fakes and on Stalwart
    test_jmap_push.py, test_jmap_push_stalwart.py       new: the push source, on the virtual clock and on Stalwart
  reactor/
    test_step_waits.py   new: whether the reactor says that a step waits
  support/
    jmap.py              new: the test server's JMAP event stream, read as a client would
    virtual_time.py      new: an event loop with a virtual clock, so a timing test waits for no real time
  test_api_history.py, test_api_history_caldav.py   new: the history route
  test_api_skip.py, test_api_skip_caldav.py         new: the skip route
  test_api_shapes.py     new: headers, bodies and success status of routes, from the OpenAPI schema
  test_app_sources.py    new: the change sources calcify builds, on a real local copy and reactor
  test_virtual_time.py   new: the virtual clock itself
  (test_api_stubs.py is gone: no route is a stub)
phase_tests/
  test_phase_4.py        new: the phase 4 test
```

## Decisions recorded by triage

All are in `docs/decisions/phase-4/`, one file per epic and one for the stories
directly under the phase epic. Every item below is marked "decided by triage"
in its file, with the date 2026-12-30 or 2026-12-31. The one deferred item is
listed under [Deferred findings](#deferred-findings).

### Stories directly under the phase epic (`calcify-yjc.md`)

- `tests/test_caldav_premises.py` has a premise for every announcement that `test_jmap_push` rests on, including a new task list announced as `Calendar`. The stream helper in `tests/support/jmap.py` takes the types to subscribe to. (decided by triage)
- The test support layer has one check that turns a refused response into `CalDavServerError`: `checked` in `tests/support/caldav_client.py`, which `tests/support/jmap.py` imports. (decided by triage)
- Rule: a premise test is owed for each server behavior a phase test waits on, not only for those the plan lists by name. (decided by triage)

### E4.1 Postpone (`calcify-yjc.1.md`)

- `test_a_due_date_that_cannot_be_written_is_refused` runs each refused due date against a task due on a day and against a task due at a time. (decided by triage)
- `_moved_start` names its condition `fits` and returns `due` directly from the `except OverflowError` branch. (decided by triage)
- `test_postponing_an_instance_leaves_its_template` gives its template a calendar schedule, so that a route that shifted the schedule would fail it. (decided by triage)
- Rule: the epoch subtraction in `_is_same_due` is deliberate and is not replaced by the codec's `instant` idiom. (decided by triage)

### E4.2 Skip (`calcify-yjc.2.md`)

- The docstring of `UnknownId` in `api/template_bodies.py` says that a request body or a stored template names the missing id. The class stays where it is. (decided by triage)
- `test_a_skip_runs_no_action_of_the_template` syncs once, while the reactor runs, and waits for the checkpoint save. It has no sync after the reactor is cancelled. (decided by triage)

### E4.3 History (`calcify-yjc.3.md`)

- The two session tests of the history route each ask for one UID that nobody holds, and are not parametrized over a "held" and an "unknown" UID. (decided by triage)
- Rule: a test parameter names a difference the test really sets up. (decided by triage)

### E4.4 JMAP push source (`calcify-zul.1.md`)

- Accepted: `src/calcify/reactor/__init__.py` exports `COUNT_APART`, though the epic plan's file list for S1 does not name that file. (decided by triage)
- Accepted: a `State.sync` pass that is cancelled leaves `last_pass_complete` at the value it had. See [Design gaps](#design-gaps-reviewers-noted). (decided by triage)
- Accepted: `JmapPush` times silence with `asyncio.timeout(60)`. On the virtual clock an event due at the very instant the timer is due loses the tie and is not read. A real clock can't produce the tie. (decided by triage)
- Accepted: S4 edits `tests/sources/test_polling.py` and adds `tests/sources/helpers.py`, though the plan's file list names only new tests. (decided by triage)
- Accepted: S5 edits `tests/sources/helpers.py`, though the plan's file list does not name it. (decided by triage)
- The docstring of `State.last_pass_complete` says that a cancelled pass leaves the value as it was. (decided by triage)
- `Syncs` in `tests/sources/test_polling.py` records when a call of it is cancelled, and `test_cancelling_ends_it` asserts on it. (decided by triage)
- The module docstring of `tests/state/test_sync_finished.py` names `State.last_pass_complete`, and the first case of its test has the id "after the load". (decided by triage)
- The docstrings of `COUNT_APART` and `Steps.retry` say "at least" and "for that step". (decided by triage)
- A redirect of the session resource and a redirect of the event stream to a second server are two tests in `tests/sources/test_jmap_stream.py`. (decided by triage)
- In `sources/jmap_stream.py`, the `TimeoutError` of the limit on opening and the `ValidationError` of the session resource are each turned into `JmapStreamError` where they arise. (decided by triage)
- `test_writes_reach_a_subscriber_without_polling` ends by asserting that calcify logged no warning. (decided by triage)
- `tests/sources/helpers.py` holds what the tests of the change sources share on the virtual clock. (decided by triage)
- The fake `Server` in `tests/sources/test_jmap_push.py` records each attempt to connect and each close once, in `log`. (decided by triage)
- The docstring of `_DEAD_SECONDS` says that an event arriving at the very instant the time runs out may not be read. (decided by triage)
- `running` in `tests/sources/helpers.py` accepts any sync callable a `ChangeSource` can run. (decided by triage)
- `leave_the_lifespan_with_push` in `tests/test_startup.py` enters the lifespan with `async with` and asserts that leaving took less than `STOP_LIMIT_SECONDS`. (decided by triage)
- Rule: a docstring that states a threshold says which side the boundary falls on and what the threshold is measured per. (decided by triage)

## Escalations

None. No story was escalated during planning, implementation or review, and
no bead carries an escalation.

Three things went to Dan outside the stories. They are recorded in the notes
of `calcify-yjc` and in `calcify-0fv`:

| What | Reason | Bead | Outcome |
|---|---|---|---|
| Postpone never shifts the template's schedule | Design 6.4 had a schedule shift. A design change is discussed with Dan first | `calcify-yjc` (notes) | Agreed with Dan on 2026-12-30, before the plan. Design changed in `bb13449` |
| Old phase 5 folded into phase 4 as E4.4 | The JMAP check (`calcify-3xr.3`) was answered by reading Stalwart's source, and phase 5 was one epic | `calcify-yjc` (notes), `calcify-zul` (closed) | Agreed with Dan on 2026-12-30. Breakdown changed in `bb13449` |
| `test_jmap_push` proves push by wall-clock timing | Dan, 2026-12-31: he does not want tests that use wall-clock time to achieve something | `calcify-0fv` | Agreed the same day: add `GET /status` and rework the test. Open, not started |

## Design gaps reviewers noted

| Story | Gap | Where it went |
|---|---|---|
| `calcify-zul.1.2` | What a cancelled sync pass does to `last_pass_complete` (`src/calcify/state/local_copy.py`). The epic plan names only a pass that was incomplete or raised | Accepted as is by triage, in `calcify-zul.1.md`: only shutdown cancels a pass, and nothing reads the property after that. The docstring now says so. A source that cancels a pass while calcify keeps running has to settle it first. No bead |

The phase plan (section 4) also lists eight choices the design leaves open.
None changes a sentence of the design. One is left for later: design section
11, risk 5, still lists the app password and shared lists as untested, and
writing the answers into the design is left to E0.4 (`calcify-3xr.4`).

## Deferred findings

Found by `bd list --label phase:4`, by `discovered-from` links into
`calcify-yjc` and `calcify-zul.1`, and by reading the open beads created from
2026-12-29 on.

| Bead | Found in | Finding | What the tidy changed |
|---|---|---|---|
| `calcify-vu8` | `calcify-yjc.1.1` | `_moved_start` and `_in_utc` in `src/calcify/model/schedules.py` repeat the start-beside-due rule of `_check` in `src/calcify/codec/writing.py` and the `at_midnight` helper of `src/calcify/codec/times.py` | Left alone, open, P3. The decisions file expected the rule to move into the model "when E4.2 needs the same rule". E4.2 did not take it: on main both copies are still there, `codec/writing.py` does not import the rule from the model, and `reactor/actions.py` and `model/instances.py` hold no third copy. Label and link were already there |
| `calcify-0fv` | `calcify-yjc.6` | Add `GET /status`, and make `test_jmap_push` prove push by observing it | Left alone, open, P2. Not a review finding: it was agreed with Dan during the run. Main has no `/status` route, and the test still waits 20 seconds and reasons from timing. Label and link were already there. It is blocked by `calcify-zul.1`, which this gate closed |

No bead needed a label or a link added, and none was closed as done.

Open beads from earlier phases that are not part of this phase: `calcify-fua`,
`calcify-hm1`, `calcify-avp`, and the phase 0 epics under `calcify-3xr`.

## Phase test

On main at `2a862a0`, after `git pull` and `uv sync --locked`:

```
uv run pytest phase_tests/test_phase_4.py --caldav-server=stalwart --runxfail
2 passed in 72.02s

uv run pytest phase_tests/test_phase_4.py
1 passed, 1 skipped in 19.14s
```

The second command runs on Radicale. The skipped test is `test_jmap_push`,
which runs on Stalwart only. Neither test carries an `xfail` marker any more.

The full suite on Radicale, also at `2a862a0`:

```
uv run pytest
2307 passed, 7 skipped in 241.67s
```

## Stalwart run

The breakdown (section 7, item 4) runs Radicale and Stalwart on every pull
request and every push to main, as two jobs of
`.github/workflows/test.yml`. The Tests workflow and the lint workflow both
passed on main at `2a862a0`.

The gate also ran the two commands `.claude/review-loop.md` gives, locally in
Docker, on main at `2a862a0`:

```
uv run pytest --caldav-server=stalwart
2314 passed in 282.26s

uv run pytest phase_tests --caldav-server=stalwart
19 passed in 204.49s
```

The second command runs everything in `phase_tests/`, which includes
`test_phase_4.py`.

The full Stalwart suite took 574 s at the phase 3 gate with 1993 tests. It now
takes 282 s with 2314, after `calcify-vzv` (`5f917df`).

One Stalwart test container is running that this gate did not start:
`calcify-test-stalwart-90bb12b3`, up for about 4 hours when the gate ended. It
was there before the gate's Stalwart runs and the gate left it alone. The
gate's own runs left no container behind.

## Beads at the gate

Child epics `calcify-yjc.1`, `calcify-yjc.2`, `calcify-yjc.3` and
`calcify-zul.1` are closed, since every story under them is closed.
`calcify-yjc` is left open for Dan.
