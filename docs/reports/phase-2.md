# Phase 2 report: shared to-do list

Date: 2026-12-30. Phase epic: `calcify-84c`. Main at `77560df` when the gate ran.

## Summary

- Every story of phase 2 is merged: 23 stories in 23 pull requests (#26 to #48).
- The phase test passes on main, against Radicale and against Stalwart.
- The full test suite passes on both servers: 1253 passed on each.
- Nothing was escalated to Dan during the phase.
- Triage deferred 5 findings to beads, and a later story already did one of
  them. Reviewers noted 2 design gaps in the merged stories: one is accepted
  as is, and one is open for Dan (`calcify-vvq`, whether an empty summary is
  allowed).
- One plan choice is marked "for Dan to see" and has not been answered: a
  finished one-off task can't be edited or deleted through calcify (see
  [Open for Dan](#open-for-dan)).
- `calcify-84c` stays open until Dan says go.

## What was built

Members create, edit, assign, claim, complete, reopen and delete tasks through
calcify, and each write reaches every open stream as soon as the CalDAV server
accepts it. An admin named in the config file lists, renames and removes
members. Task lists that appear, are renamed or go away show up without a
restart. Completing and reopening run nothing yet, because templates arrive in
phase 3.

| Unit | What it added | Stories (PR, review) |
|---|---|---|
| Phase contract (`calcify-84c.6`) | List changes and the write refusals in the model, the `WritableTaskStore` and `TaskWriter` protocols, the admin key, typed route stubs | #26, approved |
| Harness (`calcify-84c.7`, `calcify-84c.8`) | Test support for two people, JSON requests and list changes in the fake store; direct CalDAV helpers and `tests/test_caldav_premises.py`, which checks what phase 2 needs from the server | H1 (#28, approved), H2 (#29, approved without final review) |
| Phase test (`calcify-84c.9`) | The failing phase 2 test, which E2.2 made pass | #31, approved without final review |
| E2.1 Write path (`calcify-84c.1`) | Write methods in the fake and the CalDAV store, `PERCENT-COMPLETE` removed when the status changes, writes through the local copy, calcify's own changes reapplied after a refusal | 1.1 (#32, approved without final review), 1.2 (#33, approved), 1.3 (#36, approved), 1.4 (#38, approved without final review), 1.5 (#39, approved), 1.6 (#40, approved without final review) |
| E2.2 Task mutations (`calcify-84c.2`) | The task routes: create, edit, assign, claim, complete, reopen and delete, with one table of refusals and their status codes | 2.1 (#44, approved), 2.2 (#45), 2.3 (#46), 2.4 (#47), approved without final review, 2.5 (#48, approved) |
| E2.3 Member admin routes (`calcify-84c.3`) | `list.*` and `member.*` events on the stream, removed members kept in the database, admin routes to list, rename and remove members | 3.1 (#30, approved), 3.2 (#34), 3.3 (#35), 3.4 (#37), approved without final review |
| E2.4 Assignment and claiming (`calcify-84c.4`) | The assignment rule, `assign`, in the model | 4.1 (#27, approved) |
| E2.5 List changes (`calcify-84c.5`) | One warning for an unknown excluded list, new, renamed and removed lists published at each sync, writes to a removed list refused | 5.1 (#41), 5.2 (#42), 5.3 (#43), approved without final review |

"Approved without final review" is the review result the workflow recorded for
14 of the 23 stories.

## Module layout

Lines marked "new" are files added in this phase. The other files that changed
most are `state/local_copy.py`, `store/store.py`, `api/tasks.py` and
`api/events.py`.

```
src/calcify/
  app.py                 starts and stops calcify: config, first sync, poll loop, signals
  config.py              loads the TOML config file
  model/                 pure types shared by every module, no I/O
    tasks.py             tasks, task lists and members
    changes.py           what the local copy publishes: task changes and now list changes
    assignment.py        new: who a task may be assigned to
    duration.py          new: lengths of time in calendar terms (phase 1 follow-up)
    config.py            the settings in the config file, now with the admin
    ports.py             the seams between modules, now with the two write protocols and the refusals
  codec/                 iCalendar text of one object to a task, and back
    reading.py           reads a VTODO as a task
    writing.py           writes a task as a VTODO; a new status removes PERCENT-COMPLETE
    lines.py             content lines edited in place, so other lines stay as they were
    times.py             dates and times as a VTODO writes them
  store/                 the only module that talks to CalDAV
    client.py            HTTP client and the one request function
    store.py             finds task lists, loads and syncs tasks, and now creates, updates and deletes them
  state/                 the local copy of every task
    local_copy.py        every list and its tasks, kept in step with the store; applies and publishes writes
    subscriber.py        one subscriber's queue of changes
  sources/               what decides when the local copy syncs
    source.py            the interface every change source has
    polling.py           syncing on a timer
  db/                    SQLite: members and sessions
    schema.py            opens the file and migrates the schema
    database.py          members and their sessions; a removed member's row is kept
    identity.py          who signed in, and the member id and name made from it
  api/                   the HTTP API
    auth.py              sign-in and the signed-in member
    provider.py          what calcify asks of the identity provider (Authlib)
    sign_in_cookie.py    the cookie that carries a sign-in to the callback
    session.py           the session cookie and its check
    events.py            the event stream, now with list and member events
    wire.py              the model as it goes on the wire
    context.py           what the routes need at run time
    schemas.py           request and response bodies
    tasks.py             task mutations (create, edit, assign, claim, complete, reopen, delete); history is still a stub
    refusals.py          new: the status code for each way a task request is refused
    members.py           new: member management routes for the admin
    membership.py        new: member changes, made in the database and then told to the open streams
    templates.py         template definitions (typed stubs)
tests/                   unit and integration tests, one folder per module
  support/               shared fixtures: Radicale, Stalwart, identity provider, processes
    caldav_client.py     the test server driven over plain HTTP, as another client would; never imports calcify
    task_store.py        the in-memory store, now writable
    api.py               helpers for route tests
  test_caldav_premises.py  new: what phase 2 relies on from the CalDAV server
phase_tests/             the phase tests and the harness that runs calcify for them
```

## Decisions recorded by triage

All are in `docs/decisions/phase-2/`, one file per unit. Every item below is
marked "decided by triage" in its file, dated 2026-12-29 or 2026-12-30. The
contract story and E2.4 have no decisions file. Deferred items are listed under
[Deferred findings](#deferred-findings).

### Harness (`harness.md`)

- Accepted: `caldav_client._uid` finds a UID by reading content lines, not with `icalendar`, so a test does not share a misreading with calcify. (decided by triage)
- `_uid`'s docstring says that this is deliberate, and why. (decided by triage)
- The VTODO line builder lives once, as `vtodo` in `tests/support/caldav_client`. (decided by triage)
- Rule: a helper that builds or reads calendar objects for direct CalDAV use belongs in `tests/support/caldav_client`, which never imports calcify. (decided by triage)

### Phase test (`phase-test.md`)

- The phase 2 test parses each snapshot task once, into a model with `uid`, `etag` and `assignee` all required. (decided by triage)
- `_assert_upserted` fails when a named field is absent from the event. (decided by triage)
- The sort key for members is `json.dumps(value, sort_keys=True)`. (decided by triage)
- Step 3 checks that `task.upserted` carries the summary sent and a due time that is the same instant as the one sent. (decided by triage)
- Rule: a phase test reads what calcify sends through a small model of the fields its steps use; a parse failure is an `AssertionError`. (decided by triage)
- Rule: a check that a field of an event is `null` requires the key to be present. (decided by triage)

### E2.1 Write path (`calcify-84c.1.md`)

- Accepted: for an object `CalDavStore.create` has just stored, the path of the accepted `PUT` counts as the href the server gave. (decided by triage)
- `InMemoryTaskStore.sync` reports `removed` in a fixed order, which is a property of the fake only. (decided by triage)
- `_Snapshot`'s docstring says what it is: what a token's holder knows. (decided by triage)
- The sync-after-create and sync-after-update cases are two tests. (decided by triage)
- The failure test for `CalDavStore` writes makes the `PUT` and the `DELETE` themselves fail, through a `Proxy` that stops. (decided by triage)
- `CalDavStore.create` records the new href in both places itself; `_read_back` only reads. (decided by triage)
- A `PUT` the server refuses on create raises `Conflict` with `the server refused to create task <uid>`. (decided by triage)
- Reads raise `StoreError` and writes raise `NotFound` for an unmanaged list, through two helpers over one lookup. (decided by triage)
- `CalDavStore.update`'s docstring names the one exception: a new status removes `PERCENT-COMPLETE`. (decided by triage)
- Rule: a parametrized test does not branch on which parameter it received. (decided by triage)
- Rule: a test does not assert the order of `DeltaSync.removed` across stores. (decided by triage)
- Rule: a test of a write that fails for a reason other than a conflict must reach the write request. (decided by triage)
- Rule: a write method of `CalDavStore` gets its list's URL from the helper for writes. (decided by triage)
- Rule: a caller in `State` that syncs one list picks `_sync_list` or `_sync_list_or_log` by what a failed sync must do there. (decided by triage)

### E2.2 Task mutations (`calcify-84c.2.md`)

- `TaskPatch.summary` is typed `str`, so Pydantic refuses `null` itself and the schema says string only. (decided by triage)
- The `PATCH` cases on the real store are two tests that share one seeding helper. (decided by triage)
- The "every field set" request body lives once, as `EVERY_FIELD` in `tests/support/api.py`. (decided by triage)
- A route test that needs a failing write uses `WatchedStore` with `write_failure` set. (decided by triage)
- `answering_refusals` has one `except` clause per row of the epic plan's table, and each names its status code. (decided by triage)
- A test moves the clock between the refused write of a completion and its reapplied write, and expects the time of the request. (decided by triage)
- Completion-time assertions compare with literal times. (decided by triage)
- Rule: a body or task a test on the fake store presents as a success is one the real codec also accepts. (decided by triage)
- Rule: a task route test that needs a store that records, fails or holds back writes uses `WatchedStore`. (decided by triage)
- Rule: a test states the value it expects as a literal, not with the expression the code under test uses. (decided by triage)

### E2.3 Member admin routes (`calcify-84c.3.md`)

- Accepted: a stream opened while its own member is being removed can stay open until its next keep-alive session check. The phase plan allows "at its next keep-alive at the latest". (decided by triage)
- The comment on the member check in `_stream` says what the order gives; the loop does not change. (decided by triage)
- In `tests/test_api_events.py`, the call that `start_sign_in` returns gives the callback's response. (decided by triage)
- The two race tests share one helper for their ending. (decided by triage)
- A route asks for the attached `Context` with the public alias `AttachedContext`. (decided by triage)
- `test_a_rename_and_a_removal_reach_the_open_streams` reads the rename from all three streams and asserts the removed member's stream ends. (decided by triage)
- The schema test for `ON DELETE CASCADE` is named `test_deleting_a_member_row_deletes_its_sessions`. (decided by triage)
- Rule: in test names and comments, "remove" a member means `Database.remove_member`; deleting a row is "delete". (decided by triage)

### E2.5 List changes (`calcify-84c.5.md`)

- `State` keeps one `_ListRecord` per list in `_records`, replacing the three dicts `_lists`, `_held` and `_locks`. Done by story 5.3. (decided by triage)
- The list as a whole is `_ListRecord`; its tasks as of a sync token are `_ListTasks`. (decided by triage)
- `State._publish` takes `Sequence[Change]`, not `Iterable[Change]`. (decided by triage)
- `_warnings` in `tests/state/test_lists.py` counts every `WARNING` record with no logger filter, and its docstring says so. (decided by triage)
- The failed-lookup test is named `test_failed_lookup_loses_nothing_the_reads_can_show` and checks a `sync` only. (decided by triage)
- Rule: a test's name claims only what its assertions check. (decided by triage)

## Escalations

None. No story was escalated to Dan, and no bead records one.

## Open for Dan

Neither item was escalated, but each is a choice the records leave to Dan.

- **A finished one-off task can't be edited or deleted through calcify.** The
  phase plan (section 4) marks this "for Dan to see". The design says it for
  completed and skipped instances and is silent on one-off tasks. Allowing
  `DELETE` on a finished one-off task would be a change to one check in
  `TaskWriter.delete` and one row in section 1.3 of the plan. No bead tracks
  it.
- **Whether an empty summary is allowed** (`calcify-vvq`). See the next
  section.

## Design gaps reviewers noted

| Story | Gap | Where it went |
|---|---|---|
| 3.3 | A stream opened while its member is being removed stays open until the keep-alive (`Membership.subscribe` in `src/calcify/api/membership.py`, `_subscribed` in `src/calcify/api/events.py`) | Accepted as is by triage, no bead. The phase plan allows a removed member's stream to close at its next keep-alive at the latest |
| 2.3 | An empty summary clears the summary that the schema says can't be cleared (`src/calcify/api/schemas.py`, `src/calcify/codec/writing.py`). `POST` and `PATCH` both accept `"summary": ""`, and the codec then writes no `SUMMARY` line | Deferred, `calcify-vvq`. The bead says it needs Dan's call, because a minimum length changes what both routes accept |

## Deferred findings

All five are open, P3. None has a `phase:2` label: `bd list --label phase:2`
shows only the phase epic and its children. Three are found through their
`discovered-from` link; `calcify-vvq` and `calcify-3gj` have no link and were
found by their creation date and text.

| Bead | Found in | Finding |
|---|---|---|
| `calcify-59h` | phase test (`calcify-84c.9`) | The config text, `_removed` and a `TypeAdapter` are copied between the phase 1 and phase 2 tests. To be done before a phase 3 test makes a third copy |
| `calcify-l6p` | 3.3 | `_Pending` in `calcify.api.membership` is a near copy of `Changes` in `calcify.state.subscriber`. Needs a story that may touch both packages |
| `calcify-vvq` | 2.3, no link | Design gap: an empty summary clears the summary. Needs Dan's call |
| `calcify-5g5` | 5.3 and epic `calcify-84c.5` | Bug: a list deleted and made again at the same URL between two syncs keeps its old tasks on Stalwart. A known limit of choice 2 of the E2.5 plan |
| `calcify-3gj` | E2.5, before story 5.3, no link | What is held about one list is spread over three dicts. Story 5.3 did this (`_ListRecord` in `src/calcify/state/local_copy.py`, recorded in `calcify-84c.5.md`), so the bead looks ready to close. It was left open at the gate |

Open beads from phase 1 that are not part of this phase: `calcify-fua`,
`calcify-hm1` and `calcify-avp`.

## Phase test

On main at `77560df`, after `git pull` and `uv sync --locked`:

```
uv run pytest phase_tests/test_phase_2.py --runxfail
3 passed in 33.04s
```

The full suite on Radicale, also at `77560df`:

```
uv run pytest
1253 passed in 93.91s
```

## Stalwart run

The breakdown (section 7, item 4) was changed on 2026-12-29: Stalwart now runs
on every pull request and every push to main, as the `stalwart` job of
`.github/workflows/test.yml`. That job and the Radicale job both passed on
main at `77560df`.

The gate also ran the two commands `.claude/review-loop.md` gives, locally in
Docker, on main at `77560df`:

```
uv run pytest phase_tests --caldav-server=stalwart --runxfail
14 passed in 72.01s

uv run pytest --caldav-server=stalwart
1253 passed in 329.54s
```

The first command runs everything in `phase_tests/`, which includes the three
tests of `test_phase_2.py`.

The run left no containers or volumes behind: `docker ps -a` and
`docker volume ls` showed the same counts before and after (7 and 47).

## Beads at the gate

Child epics `calcify-84c.1` to `calcify-84c.5` are closed, since every story
under them is closed. `calcify-84c` is left open for Dan.
