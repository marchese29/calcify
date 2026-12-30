# Phase 1 report: live read-only state

Date: 2026-12-29. Phase epic: `calcify-num`. Main at `94e9dc8` when the gate ran.

## Summary

- Every story of phase 1 is merged: 22 stories in 22 pull requests (#4 to #25).
- The phase test passes on main, against Radicale and against Stalwart.
- **The full test suite does not pass against Stalwart: 7 failed, 631 passed.**
  All 7 are in `tests/test_startup.py` and pass on Radicale. They look like
  faults in the tests, not in calcify (see [Stalwart run](#stalwart-run)).
  Filed as `calcify-t2d`.
- Nothing was escalated to Dan during the phase.
- Triage deferred 9 findings to beads, and reviewers noted 8 design gaps in
  the merged stories.
- `calcify-num` stays open until Dan says go.

## What was built

A member signs in through an OpenID Connect provider, opens `GET /events`, and
gets a snapshot of every open task on the CalDAV account. A change made
directly on the CalDAV server arrives on the stream within one poll. Nothing is
written to CalDAV yet.

| Epic | What it added | Stories (PR, review) |
|---|---|---|
| E1.1 Phase contract (`calcify-num.1`) | Model types, the ports between modules, the login route stub | 1.2 (#4, approved) |
| E1.2 Codec (`calcify-num.2`) | Reads a VTODO as a task, writes a task back without disturbing other lines, reads and writes alarms | 2.1 (#7), 2.2 (#9), 2.3 (#10), all approved without final review |
| E1.3 CalDAV store and sync (`calcify-num.3`) | Config file loader, task list discovery, full load, sync by token | 3.1 (#14, approved), 3.2 (#16), 3.3 (#18), 3.4 (#19), approved without final review |
| E1.4 Local copy and change feed (`calcify-num.4`) | A local copy of every task that publishes changes, and a poll loop | 4.1 (#20, approved without final review), 4.2 (#21, approved) |
| E1.5 CalDAV test server (`calcify-num.5`) | Radicale test fixture, in-memory fake store, the same tests against Stalwart on request | 5.1 (#5, approved), 5.2 (#6), 5.3 (#8), approved without final review |
| E1.6 OIDC sign-in (`calcify-num.6`) | Test identity provider in its own environment, SQLite members and sessions, session check on every route, `GET /me`, logout, sign-in | 6.1 (#12, approved), 6.2 (#13, approved without final review), 6.3 (#15, approved without final review), 6.4 (#17, approved) |
| E1.7 Event stream (`calcify-num.7`) | Tasks and changes as stream events, `GET /events` | 7.1 (#22), 7.2 (#23), approved without final review |
| E1.8 Startup wiring (`calcify-num.8`) | Starts calcify from its config file, stops cleanly while streams are open | 8.1 (#24), 8.2 (#25), approved without final review |
| Phase test (`calcify-num.11`) | The failing phase 1 test, which E1.8 made pass | #11, approved |

"Approved without final review" is the review result the workflow recorded for
15 of the 22 stories.

## Module layout

```
src/calcify/
  app.py                 starts and stops calcify: config, first sync, poll loop, signals
  config.py              loads the TOML config file
  model/                 pure types shared by every module, no I/O
    tasks.py             tasks, task lists and members
    changes.py           what the local copy publishes
    config.py            the settings in the config file, secrets kept out of repr
    ports.py             the seams between modules
  codec/                 iCalendar text of one object to a task, and back
    reading.py           reads a VTODO as a task
    writing.py           writes a task as a VTODO
    lines.py             content lines edited in place, so other lines stay as they were
    times.py             dates and times as a VTODO writes them
  store/                 the only module that talks to CalDAV
    client.py            HTTP client and the one request function
    store.py             finds task lists, loads tasks, syncs what changed
  state/                 the local copy of every task
    local_copy.py        every task of every list, kept in step with the store
    subscriber.py        one subscriber's queue of changes
  sources/               what decides when the local copy syncs
    source.py            the interface every change source has
    polling.py           syncing on a timer
  db/                    SQLite: members and sessions
    schema.py            opens the file and migrates the schema
    database.py          members and their sessions
    identity.py          who signed in, and the member id and name made from it
  api/                   the HTTP API
    auth.py              sign-in and the signed-in member
    provider.py          what calcify asks of the identity provider (Authlib)
    sign_in_cookie.py    the cookie that carries a sign-in to the callback
    session.py           the session cookie and its check
    events.py            the event stream
    wire.py              the model as it goes on the wire
    context.py           what the routes need at run time
    schemas.py           request and response bodies
    tasks.py             task mutations and history (typed stubs)
    templates.py         template definitions (typed stubs)
tests/                   unit and integration tests, one folder per module
  support/               shared fixtures: Radicale, Stalwart, identity provider, processes
phase_tests/             the phase test and the harness that runs calcify for it
```

## Decisions recorded by triage

All are in `docs/decisions/phase-1/`, one file per epic. Every item below is
marked "decided by triage, 2026-12-29" in its file. Deferred items are listed
under [Deferred findings](#deferred-findings).

### Phase epic (`calcify-num.md`)

- The phase test seeds the CalDAV account before calcify starts. (decided by triage)
- `IdentityProvider.authorize` raises `IdentityProviderError` on a 5xx, so a broken provider fails CI. (decided by triage)
- `events_within` raises `AssertionError` when the stream ends before its deadline. (decided by triage)
- Every CalDAV write in the phase test is its own named statement. (decided by triage)
- A stream event is a frozen `Event(name, data)`; one function puts a snapshot in order. (decided by triage)
- `free_port` lives in `tests/support/process.py`. (decided by triage)
- Rule: in `phase_tests`, an `AssertionError` is raised only for what calcify did. (decided by triage)
- Rule: a change to the phase test's steps is checked against a stand-in or the plan, not by the suite reporting xfailed. (decided by triage)

### E1.2 Codec (`calcify-num.2.md`)

- Accepted: `decode` uses a subclass of `icalendar`'s parser to keep times and `X-CALCIFY-*` values as written, bounded by the `<8` pin. (decided by triage)
- Accepted: whole days in a `DURATION` are calendar days however written (`PT24H` reads as `P1D`). (decided by triage)
- Accepted: `update` reads the text twice, once to compare and once for line positions. (decided by triage)
- Accepted: an unpaired surrogate raises `UnicodeEncodeError`, not `UnwritableTask`; the API can't deliver one. (decided by triage)
- Accepted: `lines.scan` keeps its loop state in local variables. (decided by triage)
- No timezone lookup state outlives one `decode`. (decided by triage)
- The three `X-CALCIFY-*` values are kept as written by the parser. (decided by triage)
- `DUE`, `DTSTART` and `COMPLETED` accept only the three iCalendar forms; anything else is `UnreadableTask`. (decided by triage)
- `icalendar` is pinned to `>=7.3.3,<8`. (decided by triage)
- `CATEGORIES` is always read as a `vCategory`, whatever its `VALUE` parameter. (decided by triage)
- The rule for which VTODO is the task is one function, used by `decode` and `lines.scan`. (decided by triage)
- `reading.read` returns triggers as a mapping by `VALARM` index, with no `None` entries. (decided by triage)
- Helpers shared by codec test modules live in `tests/codec/ics.py`. (decided by triage)
- Rule: a test that decoding doesn't depend on earlier decodes uses vendor-prefixed TZIDs with and without the leading slash. (decided by triage)
- Rule: a property read through a type-specific attribute is tested with an explicit `VALUE` parameter too. (decided by triage)
- Rule: a test that changes a field through `update` asserts the saved text decodes to the given task. (decided by triage)
- Rule: where the saved text isn't meant to decode to the given task, the test asserts the task it does decode to. (decided by triage)
- Rule: codec tests load samples only through `sample()`. (decided by triage)

### E1.3 CalDAV store and sync (`calcify-num.3.md`)

- Accepted: the defaults for `exclude_lists` and `poll_interval_seconds` are written in both the model and the loader. (decided by triage)
- Discovery starts from the client's own URL, so a password in `caldav.url` never reaches a request URL or a traceback. (decided by triage)
- A principal or home href that can't be parsed is a `StoreError`. (decided by triage)
- Every rule of the request function has a scripted test that fails without it. (decided by triage)
- The test for a server that never answers has its own 10 second limit. (decided by triage)
- Helpers in `tests/store/` raise `CalDavServerError` when the test server refuses a write. (decided by triage)
- An object's ETag and text travel as a small frozen type with named fields. (decided by triage)
- A sync report entry with status 507 is the truncation marker whatever its href. (decided by triage)
- `codec.decode` raises `NoTask` only when every top-level component is a `VCALENDAR` and none holds a VTODO. (decided by triage)
- A scripted test answers a `sync` report in two pages, with a deletion on the first. (decided by triage)

### E1.4 Local copy and change feed (`calcify-num.4.md`)

- A test syncs one more change after a slow subscriber has been ended, to show it holds up nobody else. (decided by triage)

### E1.5 CalDAV test server (`calcify-num.5.md`)

- Accepted: `new_caldav_account` is a public session-scoped fixture beside `caldav_server`. (decided by triage)
- `test_accounts_are_separate` shows the helper finding something before it asserts another listing is empty. (decided by triage)
- A sync test also syncs with the token of a delta that reported changes and expects nothing. (decided by triage)
- `tests/test_task_store.py` has no `typed: TaskStore = store` alias. (decided by triage)
- A Stalwart startup error carries the container's log from both streams. (decided by triage)
- One test runs pytest with `--caldav-server=stalwart` and no Docker, and expects an error that names Docker. (decided by triage)
- Each test server has its own module in `tests/support/`. (decided by triage)
- An error from Stalwart's command line tool names the Stalwart command, not Docker. (decided by triage)
- `wait_until_answering` takes `running` as a required argument. (decided by triage)
- Rule: whatever selects the server for `caldav_server` selects it for `new_caldav_account` too. (decided by triage)
- Rule: a status asserted for a request refused on access grounds allows both 403 and 404. (decided by triage)

### E1.6 OIDC sign-in (`calcify-num.6.md`)

- Accepted: the 40-character limit applies to the base of a member id; a `-2` suffix can make it longer. (decided by triage)
- Each migration step re-reads `PRAGMA user_version` inside its own transaction. (decided by triage)
- `Identity` turns a blank `name` or `preferred_username` into `None` when built. (decided by triage)
- The limit's constant is named `_MAX_BASE_ID_LENGTH`. (decided by triage)
- The `clock` fixture is defined once, in `tests/conftest.py`. (decided by triage)
- Route tests sign in through one function, `sign_in` in `tests/support/api.py`. (decided by triage)
- `fetch_identity` refuses a blank or non-string `sub`, and claims that don't encode as UTF-8, with 400. (decided by triage)
- The `error` value in the sign-in log is written only when it has the shape of an OAuth error code. (decided by triage)
- `SignInError` takes an error code directly, so Authlib stays inside `calcify.api.provider`. (decided by triage)
- `PendingSignIn.parse` refuses a cookie with an empty part. (decided by triage)
- A database fault after a matching `state` answers 500 and still clears the sign-in cookie. (decided by triage)
- The secrecy check looks for each part of the sign-in cookie and every access token. (decided by triage)
- Rule: a check for a blank claim in `calcify.db` outside `Identity`'s construction is a finding. (decided by triage)

### E1.7 Event stream (`calcify-num.7.md`)

- Accepted: when the keep-alive's session check raises on an open stream, the response is cut off, not ended normally. It fails closed. (decided by triage)
- The test stream reader returns a frozen `Event(name, data)`. (decided by triage)
- `_subscribed` declares `SignedInMember` itself. (decided by triage)
- The result of `_subscribed` reaches the handler through a named alias, `Subscribed`. (decided by triage)
- The `dead_token` fixture lives in `tests/conftest.py`. (decided by triage)
- The fixed -05:00 offset in the wire tests is named `UTC_MINUS_5`. (decided by triage)
- Rule: a test constant for a fixed UTC offset is named for the offset. (decided by triage)
- Rule: a dependency that must run after the session check declares it in its own signature. (decided by triage)

### E1.8 Startup wiring (`calcify-num.8.md`)

- Accepted: the lifespan wraps a stop signal only when the handler before it is a function; a default or ignored signal is left alone and not noted. (decided by triage)
- Accepted: the steady publisher is written out in two event tests, because E1.7's tests had to pass unchanged. (decided by triage)
- `tests/test_startup.py` stores its test tasks with `put_task`. (decided by triage)
- `failed_start` asks `serves(port, process)`. (decided by triage)
- The `lifespan_config` fixture returns `None` and has no `yield`. (decided by triage)
- A stop during the first sync is shown by a refused connection, not by uvicorn's log. (decided by triage)
- `StoppedError`'s message doesn't name the work it raced. (decided by triage)
- `STOP_SIGNALS` is defined once and parametrizes `test_it_stops_with_streams_open`. (decided by triage)
- Rule: a fixture used only through `usefixtures`, with no teardown, returns `None` without a `yield`. (decided by triage)
- Rule: a test doesn't prove something didn't happen by the absence of a third party's log line. (decided by triage)

## Escalations

None. No story was escalated to Dan, and no bead records one.

## Design gaps reviewers noted

| Story | Gap | Where it went |
|---|---|---|
| 2.2 | Generated VTIMEZONEs stop at 2038, and no test checks their offsets | Deferred, `calcify-4go` |
| 2.2 | A time with fractions of a second loses its timezone and always counts as changed | Deferred, `calcify-91w` |
| 2.3 | Whole days in a `RELATED=END` trigger are elapsed time to calcify but calendar days to other clients | Deferred, `calcify-926` |
| 3.1 | Some unusable config values load without complaint | Deferred, `calcify-3fs` |
| 6.2 | A username with nothing usable in it hides a usable name | Deferred, `calcify-6bj` |
| 6.2 | A numbered member id can be longer than 40 characters | Accepted as is by triage, no bead |
| 7.2 | No rule for a session check that fails with an error while the stream is open | Accepted as is by triage (fails closed), no bead |
| 8.2 | A stop signal left at its default or ignored is not noted at all | Accepted as is by triage, no bead |

Two more gaps were filed by reviewers but not carried in the unit results:
`calcify-f32` (story 2.1) and `calcify-3ra` (the phase test story). Both are in
the next table.

The three gaps accepted without a bead are answered only in the decisions
files. The epic plans still don't state a rule for them.

## Deferred findings

All are open. None of the nine deferred beads has a `phase:1` label; they are
found through their `discovered-from` link.

| Bead | Found in | Finding |
|---|---|---|
| `calcify-f32` | 2.1 | One malformed secondary property (for example `PRIORITY:high`) hides the whole task. Needs a rule in the epic plan |
| `calcify-4go` | 2.2 | Generated VTIMEZONEs stop at 2038, and no test checks their offsets |
| `calcify-91w` | 2.2 | A time with fractions of a second loses its timezone and always counts as changed. Rule needed by E2.1 |
| `calcify-926` | 2.3 | Whole days in a `RELATED=END` trigger: elapsed time or calendar days. Rule needed by E2.1 |
| `calcify-3fs` | 3.1 | Some unusable config values load without complaint |
| `calcify-6bj` | 6.2 | A username with nothing usable in it hides a usable name |
| `calcify-3ra` | phase test (`calcify-num.11`) | The `authlib<1.10` constraint for the test provider also binds calcify. Story 6.1 moved the provider into its own environment, and `pyproject.toml` now has `authlib>=1.10` with no constraint, so this bead looks ready to close. It was left open at the gate |
| `calcify-2sv` | 8.1 | `Proxy` and the account helpers are shared across test areas but live in `tests/store` |
| `calcify-4cu` | 8.1 | A phase test docstring still refers to the removed xfail |

Other open beads with the `phase:1` label:

| Bead | What |
|---|---|
| `calcify-fua` | Add samples captured from Reminders to the codec tests. Waits on phase 0 (`calcify-3xr.2`) |
| `calcify-t2d` | Startup tests fail against Stalwart. Filed at this gate, see below |

## Phase test

On main at `94e9dc8`, after `git pull` and `uv sync --locked`:

```
uv run pytest phase_tests/test_phase_1.py --runxfail
1 passed in 19.73s
```

## Stalwart run

The breakdown (section 7, item 4) asks for a Stalwart run at each phase gate.
The repo provides it: `README.md` documents two commands, which need Docker.
Both were run on main at `94e9dc8`, on Stalwart from the images the fixture
pins.

```
uv run pytest phase_tests --caldav-server=stalwart --runxfail
3 passed in 45.52s

uv run pytest --caldav-server=stalwart
7 failed, 631 passed in 206.61s
```

The phase test passes on Stalwart. The full suite does not. The 7 failures are
all in `tests/test_startup.py`, and a second run of that file alone gave the
same 7 (13 passed):

- `test_a_start_that_fails[password refused]`
- `test_nothing_is_served_until_the_first_sync_is_done`
- `test_later_tasks_arrive_also_after_an_outage`
- `test_it_stops_while_a_poll_waits`
- `test_signals_are_noted_and_passed_on`
- `test_no_handlers_outside_the_main_thread`
- `test_nothing_is_left_running_or_open`

What the output shows:

- The "password refused" case expects the text `PROPFIND / failed:
  AuthorizationError`. On Stalwart the account URL has a path, and calcify
  logs `PROPFIND /dav/cal/ failed: AuthorizationError`. Calcify refused the
  start correctly; the expected text is wrong for Stalwart.
- The others end in `AnswerError: PROPFIND / gave HTTP 404` from the store's
  list discovery, or in calcify exiting at startup.

The likely cause is in the tests: they point calcify at the root of the test
proxy, which drops Stalwart's `/dav/cal/` path. This was not confirmed by a
fix. E1.8's plan did not ask its implementer for a Stalwart run, so no pull
request showed it. Filed as `calcify-t2d`.

The run left no containers or volumes behind: `docker ps -a` and
`docker volume ls` showed the same counts before and after.

## Beads at the gate

Child epics `calcify-num.1` to `calcify-num.8` are closed, since every story
under them is closed. `calcify-num` is left open for Dan.
