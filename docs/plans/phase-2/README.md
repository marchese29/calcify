# Phase 2: Shared to-do list

Phase epic: `calcify-84c`. Date: 2026-12-29. Revised after each of two refute
rounds; section 5 says what changed.

This plan covers the phase only. It fixes the contract the lanes share, the
phase test, and the order of the epics. Each epic gets its own plan in this
folder when it starts. It ranks below the
[design](../../design/2026-11-21-caldav-storage.md); numbers in brackets are
design sections. The breakdown is
[here](../../design/2026-12-29-implementation-breakdown.md).

What phase 2 adds: members create, edit, assign, claim, complete, reopen and
delete tasks through calcify; an admin lists, renames and removes members; task
lists that appear, change or go away show up without a restart. Completing and
reopening run nothing yet, because templates arrive in phase 3.

## 1. Contract

The Domain lane owns the contract. There is no contract epic in this phase, so
the contract is one story directly under `calcify-84c` (1.5). Everything in
`calcify.model` is changed only by the Domain lane.

### 1.1 Model types

Added to `calcify.model`. All are frozen dataclasses with slots, as in phase 1.

| Type | Where | Fields or meaning |
| --- | --- | --- |
| `ListAdded` | `changes` | `list`: a task list appeared on the account |
| `ListUpdated` | `changes` | `before`, `after`: a task list's name changed |
| `ListRemoved` | `changes` | `list`: a task list went away |
| `ListChange` | `changes` | `ListAdded \| ListUpdated \| ListRemoved` |
| `Change` | `changes` | `TaskChange \| ListChange` |
| `Conflict` | `ports` | Exception: the task is not at the ETag the write was made against |
| `NotFound` | `ports` | Exception: no such task list, or no such task in it |
| `WrongStatus` | `ports` | Exception: the task's status does not allow the change, such as editing a finished task |
| `UnwritableTask` | `ports` | Exception (a `ValueError`): the task has values that can't be stored. Moves here from `calcify.codec`, which keeps exporting it |
| `Config.admin` | `config` | `MemberId \| None`, default `None` (1.4) |

`Task`, `TaskList` and `Member` do not change. `Task.assignee` already holds the
member id from `X-CALCIFY-ASSIGNEE`, and the codec already reads and writes it
[4.2].

One rule joins the model, written by E2.4 in a new `calcify.model.assignment`:

```python
class UnknownMember(ValueError):
    """The assignee is not a current member."""


def assign(task: Task, assignee: MemberId | None, members: Collection[Member]) -> Task: ...
```

- `assign` returns the task with the new assignee. `None` unassigns.
- It raises `UnknownMember` when `assignee` names no member in `members`.
- It never looks at the task's current assignee, so a task whose assignee is
  unknown can be reassigned or unassigned, and anyone may take a task that is
  assigned to someone else [6.3].

### 1.2 Seams between lanes

`calcify.model.ports` gains two protocols. `TaskStore`, `TaskFeed`, `FullSync`,
`DeltaSync` and `StoreError` stay as they are.

```python
class WritableTaskStore(TaskStore, Protocol):
    """Implemented by calcify.store and by the in-memory fake. Used by calcify.state."""

    async def create(self, task: Task) -> Task: ...
    async def update(self, task: Task) -> Task: ...
    async def delete(self, task: Task) -> None: ...


class TaskWriter(Protocol):
    """Implemented by calcify.state. Used by calcify.api, and by the reactor from phase 3."""

    async def create(self, task: Task) -> Task: ...
    async def change(
        self, list_id: ListId, uid: TaskUid, change: Callable[[Task], Task], *, if_match: ETag | None
    ) -> Task: ...
    async def delete(self, list_id: ListId, uid: TaskUid, *, if_match: ETag) -> None: ...
```

`Subscription.changes` becomes an async iterator of `Change`.

**The store (E2.1).**

- `create` stores a new object with `If-None-Match: *` [5.6]. `task.etag` is
  ignored. If an object with that UID exists, it raises `Conflict`.
- `update` and `delete` send `task.etag` with `If-Match` [5.7]. If the server
  refuses, or the object is gone, they raise `Conflict`. That includes a
  `delete` of an object another client already deleted.
- `update` changes only the fields calcify models, on the object as the server
  holds it. Every other line of the object is kept, so what another client
  wrote survives [tenet 2]. There is one exception: a write that changes the
  status removes the object's `PERCENT-COMPLETE` line, so a reopened task is
  not left at 100 percent and shown as done by another client.
- `create` and `update` return the task as it is now stored, with its new ETag.
  The returned task equals what the next `sync` reports for that object, unless
  someone changed it in between.
- A task the codec refuses raises `UnwritableTask` and nothing is sent.
- A server that can't be reached, or an answer that can't be used, raises
  `StoreError`, as for reads.
- A write to a list the store does not manage raises `NotFound` and sends
  nothing. The store manages the lists its `lists` returns, so an excluded
  list and a calendar that holds only events are refused [3.1, 3.2]. This is
  for the three write methods only: `load` and `sync` keep raising `StoreError`
  for an unknown list, as in phase 1. The in-memory fake follows the same
  split.
- The store's map from href to UID (phase 1, 1.2) learns the objects it creates
  and forgets the ones it deletes.

**The local copy (E2.1).** `State` satisfies `TaskWriter` as well as `TaskFeed`.

- A write is applied to the local copy and published to subscribers as soon as
  the server accepts it, before the call returns [7.2]. The change is a
  `TaskAdded`, `TaskUpdated` or `TaskDeleted`, the same as for a sync.
- A later sync that reports the same object at the same ETag publishes nothing.
- A write to a list and a sync of that list never overlap.
- `create` raises `NotFound` when `task.list_id` is not a list the copy holds,
  and the store is not called. Otherwise it returns the stored task.
- `change` returns the stored task after the change, with its new ETag.
- **Order of checks in `change` and `delete`.** Each check runs only if the
  ones before it passed, and nothing is sent unless all pass:
  1. The list and the task are held, or `NotFound`.
  2. With `if_match` given, it equals the held task's ETag as an exact string,
     or `Conflict`.
  3. For `change`: the callable is called with the held task. Its exception
     propagates. For `delete`: the held task is open, or `WrongStatus` [5.5].
- If the callable's result equals the held task, nothing is written and the
  held task is returned.
- **With `if_match` given** (requests from people): if the server refuses the
  write, the state syncs that list once, so the stream carries the task as it
  now is, and then raises `Conflict`. It does not reapply.
- **With `if_match=None`** (calcify's own changes: completing, and the reactor
  later): on a refusal the state syncs that list and runs the checks again on
  the task as it now is, up to three attempts in all [5.7]. After the third
  refusal it raises `Conflict`. If the task is gone after a sync it raises
  `NotFound`.
- `StoreError` and `UnwritableTask` propagate. The local copy keeps what it had.

**List changes (E2.5).** Each sync asks the store for its lists again [3.2].

- A new list: `ListAdded`, then a `TaskAdded` for each task in it.
- A list that went away: a `TaskDeleted` for each task held in it, then
  `ListRemoved`.
- A renamed list: `ListUpdated`.
- `Subscription.lists` is taken at the same moment as `open_tasks` and
  `changes`, as before.
- If the list lookup fails with `StoreError`, the copy keeps the lists it had.

### 1.3 Routes and events

Every route below needs a session (401 without one), as in phase 1.

**Task routes [7.2].** The request and response bodies are the ones already in
`api/schemas.py`: `TaskCreate`, `TaskPatch` and `WriteResult`.

| Route | Request | Success | Refusals |
| --- | --- | --- | --- |
| `POST /lists/{list}/tasks` | `TaskCreate` | 201, `WriteResult` | 404 unknown list. 422 unknown assignee or unwritable values |
| `PATCH /lists/{list}/tasks/{uid}` | `TaskPatch`, `If-Match` | 200, `WriteResult` | 404. 412 stale ETag. 409 the task is not open. 422 as for `POST` |
| `POST /lists/{list}/tasks/{uid}/complete` | No body, no `If-Match` | 200, `WriteResult` | 404. 409 the task is not open |
| `POST /lists/{list}/tasks/{uid}/reopen` | No body, `If-Match` | 200, `WriteResult` | 404. 412. 409 the task is not completed |
| `DELETE /lists/{list}/tasks/{uid}` | `If-Match` | 204 | 404. 412, also when another client already deleted the object. 409 the task is not open |

- **Order of refusals.** When more than one applies: 401, then 422 for a
  request whose shape is wrong, then 404, then 412, then 409 or 422 for
  `UnknownMember` and `UnwritableTask`.
  - A request has the wrong shape when `If-Match` is missing on a route that
    takes it, the body is not a valid `TaskCreate` or `TaskPatch`, or a
    `TaskPatch` has `"summary": null`. These are decided before the task is
    looked up, so a `PATCH` with `"summary": null` on an unknown task is 422.
    E2.2 makes `TaskPatch` refuse a `null` summary when the body is validated.
  - The last three follow the order of checks in 1.2. A stale ETag with an
    unknown assignee is 412. A reopen with a stale ETag on a task that is open
    again is 412.
- `POST` gives the task a random UUID as its UID [5.6]. It has no template. A
  list that is excluded or unknown is 404.
- In a `TaskPatch`, a field that is absent is kept and `null` clears it:
  `description`, `due`, `start`, `alarm` and `assignee` become unset,
  `priority` becomes 0 and `categories` becomes empty. `summary` has no
  cleared state, so `"summary": null` is 422.
- A missing `If-Match` header is a 422, as the stubs answer today. An
  `If-Match` on `/complete`, which takes none, is ignored.
- `Conflict` on a route that takes `If-Match` is 412. On `/complete`, which
  takes none, it is 409. `WrongStatus` is 409.
- `StoreError` is 502. `UnwritableTask` and `UnknownMember` are 422.
- Completing sets the status to completed and the completion time to now, in
  whole seconds. Reopening sets the status back to open and clears the
  completion time. A cancelled task can't be reopened (409).
- **Finished tasks [5.5].** Calcify never edits or deletes a completed or
  cancelled task. `PATCH` and `DELETE` on one return 409, and reopen is the
  one route that touches a completed task. This holds for every task, one-off
  or instance. An open instance is treated like any other open task in this
  phase.
- **Assignment [6.3].** The assignee on `POST` and `PATCH` goes through
  `assign` (1.1) with the current members. Claiming is
  `PATCH {"assignee": "<own id>"}` with `If-Match`, so when two members claim
  the same task, the second gets 412. An assignee id that names no member is
  sent on the wire unchanged; the client shows it as unknown by comparing with
  the members it holds [3.1].
- The stream needs no new task events. The mapping in phase 1 (1.3) already
  turns a completed task that is open again into `task.upserted`.

**Member routes [6.9].** Only the admin member (1.4) may call them. Anyone else
gets 403, whatever else is wrong with the request: the order is 401, 403, then
422 for a body that is not valid, then 404, then 409.

| Route | Request | Success | Refusals |
| --- | --- | --- | --- |
| `GET /members` | | 200, a list of `Member` | 403 |
| `PATCH /members/{id}` | `{"name": "..."}` | 200, `Member` | 403. 404. 422 empty name |
| `DELETE /members/{id}` | | 204 | 403. 404. 409 the admin removing themself |

- There is no create route: a member comes into being by signing in [6.9].
- A rename changes the name only. The id never changes [6.3]. Signing in again
  does not undo a rename.
- **Removing a member.**
  - Their sessions end. Their next request gets 401, and their event stream
    closes at its next keep-alive at the latest.
  - They leave `GET /members` and the snapshot. `PATCH` and `DELETE` on their
    id are 404. Tasks assigned to them keep the id and show as unknown.
  - Their id is retired, not freed. The database keeps the row, marked
    removed, so the id stays tied to that person's `sub` and no other person
    is ever given it [6.3]. Someone new whose username gives the same id gets
    the next free one (`dana-2`).
  - Who may sign in is the provider's job [6.9], so a removed person can sign
    in again. They come back as the same member, with the same id and the name
    they last had, and the stream sends `member.upserted`.
- E2.3 adds these three routes to the API tables in design section 7, in the
  same pull request as the routes.

**Events [7.1].** New in this phase, in the same form as phase 1:

| Event | Data | Sent when |
| --- | --- | --- |
| `member.upserted` | The wire `Member` | A member signs in for the first time, comes back after being removed, or is renamed |
| `member.removed` | The wire `Member`, as it was | A member is removed |
| `list.upserted` | The wire `TaskList` | `ListAdded` or `ListUpdated` (the list after the change) |
| `list.removed` | The wire `TaskList`, as it was | `ListRemoved` |

- The members in a snapshot and the member events after it are taken so that
  no member change is missed or repeated.
- Every event is api code. E2.5 ends at `Subscription.changes`; E2.3 maps list
  changes to `list.*` events along with its own `member.*` events.

### 1.4 Config file

One new key, at the top level:

```toml
admin = "dana"  # the admin's member id; default none
```

- It names the admin by member id [6.9]. Phase 1 fixed how a member's id is
  made from the provider's claims at first sign-in.
- Without the key, or while no current member has that id, nobody is the admin
  and the member routes answer 403 to everyone.
- The value must be a valid member id (`[a-z0-9-]+`), or startup fails.
- The start command and import rule from phase 1 (1.4) stand.

### 1.5 The contract story

One light-track story under `calcify-84c`, unit `contract`. It adds types,
protocols and stubs and has no behavior:

- The types in 1.1 except `calcify.model.assignment`, which E2.4 writes.
- The two protocols in 1.2 and the wider `Subscription.changes`. So that main
  stays green, `api/wire.change_event` accepts a `Change` and returns `None`
  for a list change until E2.3 maps it.
- `UnwritableTask` moved to `calcify.model.ports`, with `calcify.codec` still
  exporting the same class.
- The `admin` key in the loader and in `Config`, with its validation, and in
  the README's config example.
- Stubs that raise `NotImplementedError`: `POST .../reopen` and the three
  member routes, with their request and response shapes, behind the session
  check. `tests/test_api_stubs.py` gains their cases, and the 401 cases cover
  them.
- The wire shapes of the four events in 1.3.

It touches `src/calcify/model/`, `src/calcify/config.py`,
`src/calcify/codec/` (the one import), `src/calcify/api/` (stubs and shapes),
`tests/` and `README.md`. Touching files of other lanes for stubs and moved
names follows phase 1's contract story. It does not change `calcify.state`,
`calcify.store` or `tests/support/`.

## 2. Phase test

`phase_tests/test_phase_2.py`, in the `phase_tests` suite beside `tests/`. Run
it with:

```bash
uv run pytest phase_tests/test_phase_2.py --runxfail
```

It starts the CalDAV test server, the test identity provider and calcify, each
as a separate server, with the phase 1 harness. It drives calcify only over
HTTP and never imports the `calcify` package. Direct CalDAV requests stand in
for another client, such as Reminders.

The rules from phase 1's decisions hold: an `AssertionError` only for what
calcify did, any other exception for a broken server or harness; every direct
CalDAV write is its own named statement; nothing may rely on behavior only
Radicale has, as the suite also runs on Stalwart in CI. A wait for an event
that times out is an `AssertionError`, as `next_event` already makes it.

**Timing.** Calcify polls every 30 seconds. The test can't choose when a poll
runs, so no single step may depend on it:

- "Both streams" means each stream gets the event within 5 seconds of the
  response.
- Steps 3 to 9 hold eight writes and, when calcify is right, take a few
  seconds in all. Two polls are 30 seconds apart, so at most one or two of
  those 5 second waits can be met by a poll. A calcify that does not publish
  its own writes therefore fails, whenever the polls fall.
- Step 6 passes whichever of the poll and the `PATCH` comes first.
- Step 10 is the one step that waits for a poll: 35 seconds, one interval and
  the time to sync.

Seeded before calcify starts:

- One task list, `home`.
- One open task in it, written directly, that carries two properties calcify
  does not model (`X-APPLE-SORT-ORDER` and `LOCATION`). Step 4 checks that
  both survive calcify's edit [tenet 2].
- The config names the first member as admin (`admin = "dana"`).

**What the test needs from the CalDAV server.** Steps 3 to 12 rest on things
the CalDAV server does, not calcify. The strict marker stops the test at step 1
until the phase is nearly done, so nothing in those steps would show a server
that behaves differently until then. Two checks close that gap, and both run on
Radicale and on Stalwart from the day they merge:

- Before calcify starts, the test reads the seeded object back directly. If
  `X-APPLE-SORT-ORDER` or `LOCATION` is missing, it raises `CalDavServerError`.
  That is not an `AssertionError`, so the marker does not hide it and the run
  fails at once. A miss in step 4 is then calcify's doing.
- `tests/test_caldav_premises.py`, beside `tests/test_caldav_server.py`, checks
  each thing the later steps rely on, using only the helpers in
  `tests/support/caldav_client`:
  - An object stored with `X-APPLE-SORT-ORDER` and `LOCATION` is read back
    with both lines (step 4).
  - The ETag a `GET` gives after a direct write is the same on a second `GET`,
    equals the `getetag` a sync report gives for the object, and differs from
    the ETag before the write (steps 3 and 6).
  - A VTODO calendar made while another calendar already holds objects is
    found from the calendar home (step 10).
  - Listing a calendar's objects gives each one by its UID when its file name
    is something else (steps 3 and 12).
  - A renamed calendar is read back with its new name, and a deleted calendar
    is gone from the calendar home. E2.5's store tests rely on these.

Steps. Two people, A (the admin) and B, each with an open event stream from
step 2 on.

1. A signs in through the identity provider and opens `GET /events`. B then
   signs in. `GET /me` gives each their own id; A's is `dana`. A's stream gets
   `member.upserted` for B.
2. B opens `GET /events`. Its snapshot holds both members, the list and the
   seeded task.
3. **Create.** A sends `POST /lists/home/tasks` with a summary, a timed due
   date and B as assignee. It returns 201 with a UID and an ETag. Both streams
   get `task.upserted` with that ETag and assignee. The CalDAV server holds the
   object, and its ETag is the one returned.
4. **Edit.** B sends `PATCH` on the seeded task with its snapshot ETag,
   changing the summary and clearing nothing. It returns 200 with a new ETag
   and both streams get `task.upserted`. Read directly, the object has the new
   summary and still has both unmodeled properties.
5. **Assign and claim.** A creates a second task with no assignee. B claims it
   with `PATCH {"assignee": "<B's id>"}` and the ETag from the stream: 200. A
   then tries to claim it with the ETag from before B's claim: 412. Both
   streams show B as the assignee. A `PATCH` that sets an assignee id naming no
   member returns 422.
6. **Stale edit.** A direct CalDAV write changes the summary of the task from
   step 3. A then sends `PATCH` with the ETag calcify last gave: 412. Counting
   from the direct write, not from the 412, each stream gets `task.upserted`
   with the summary and the ETag of the direct write, by 5 seconds after the
   412 at the latest. If the poll ran first, the event is there before the
   `PATCH` and calcify refuses from its own copy. Otherwise the server refuses
   and calcify syncs the list. The object on the server is the direct write,
   untouched.
7. **Complete.** B sends `POST .../complete` on the claimed task: 200 with a
   new ETag. Both streams get `task.removed` with reason `completed`. Read
   directly, the object is completed and has a completion time. A second
   `complete` returns 409. A `PATCH` and a `DELETE` on it with the new ETag
   return 409, and the object is unchanged.
8. **Reopen.** A sends `POST .../reopen` with the ETag from step 7: 200. Both
   streams get `task.upserted`, with B still the assignee. Read directly, the
   object is open and has no completion time. A `reopen` with the step 7 ETag
   again returns 412.
9. **Delete.** A sends `DELETE` on the step 3 task with a stale ETag: 412.
   With the current ETag: 204. Both streams get `task.removed` with reason
   `deleted`.
10. **Lists.** A direct CalDAV request makes a second task list. Within 35
    seconds both streams get `list.upserted`. A creates a task in it: 201.
11. **Members.** B calls `GET /members`: 403. A calls it and gets both
    members. A renames B: both streams get `member.upserted` with the new
    name and the same id. A removes B: A's stream gets `member.removed`, and
    B's `GET /me` returns 401. A new connection's snapshot holds one member,
    and the task B claimed still carries B's id as assignee. B signs in again:
    `GET /me` gives the same id and the name A set, and A's stream gets
    `member.upserted`.
12. **What the server holds.** Read directly, the CalDAV account holds exactly
    these tasks: the seeded task (edited), the claimed task (open, assigned to
    B's id) in `home`, and the step 10 task in the second list. The step 3
    task is gone.

Steps 1, 10 and 11 go beyond the breakdown's sentence for this phase, so that
every epic of the phase is exercised over HTTP.

**Failing until the phase is done.** As in phase 1: the test is marked
`xfail(strict=True, raises=AssertionError)`, and CI already runs
`uv run pytest phase_tests` on Radicale and on Stalwart. When E2.2's last story
makes the test pass, that story removes the marker, which is the same agreed
exception to lane ownership as in phase 1. `--runxfail` ignores the marker, so
the gate command can't pass on an expected failure. Right after the contract
story the first failure is step 1's wait for `member.upserted`.

**Two Ops units.** The harness changes and the phase test are separate units,
so the epics that need only the harness don't wait for review of a test that
can't run past step 1 yet.

*Unit `harness`*, two stories, both merged before E2.1 and E2.3 start:

- **H1, test support without CalDAV.**
  - The identity provider signs in two different people. Each has a
    `preferred_username`, so a test knows the admin's member id before calcify
    starts. Tests that use the fixture today keep passing.
  - `phase_tests/calcify_client.request` can send a JSON body.
  - In `tests/support/task_store.py`, the fake's `delete(list_id, uid)`, which
    acts as another client, is renamed `remove`, with all its call sites
    (`tests/test_task_store.py`, `tests/test_api_events.py`,
    `tests/state/test_sync.py`). That frees the name for the protocol's
    `delete(task)`, which E2.1 adds.
  - The fake can add, rename and remove a list, as another client would, so
    E2.5 can test list changes without changing the fake.
- **H2, direct CalDAV helpers and the server checks.**
  - `tests/support/caldav_client` can read an object's lines, list a
    calendar's objects by UID, rename a calendar and delete a calendar.
  - `tests/test_caldav_premises.py`, as listed above.

*Unit `phase-test`*, one story, **P1**. Only E2.2 waits on it:

- `phase_tests/test_phase_2.py`, with the read-back of the seeded object.
- `phase_tests/test_no_calcify_import.py`, which reads every Python file under
  `phase_tests/` and fails if one imports `calcify`. Until now only a
  docstring said so.

## 3. Epics, lanes and order

Three agents run at once at most.

| Unit | Lane | Waits on | Why |
| --- | --- | --- | --- |
| Contract (`contract`) | Domain | Nothing | Every lane builds on its types, protocols and stubs |
| Harness (`harness`) | Ops | Contract | Reshapes `tests/support/` and renames the fake's `delete` across shared test files, so it goes before the epics that use those files. The fake's rename needs nothing from the contract, but the unit follows it to keep one order |
| E2.4 Assignment and claiming (`calcify-84c.4`) | Domain | Contract | Writes `assign` in the model. It touches no shared test support, so it runs beside the harness |
| Phase test (`phase-test`) | Ops | Contract, harness | Follows the contract's routes, events and `admin` key, and uses the harness's two people, JSON body and CalDAV helpers |
| E2.1 Write path (`calcify-84c.1`) | Storage | Contract, harness | Implements `WritableTaskStore` and `TaskWriter`. Its store tests read an object's lines with the helper from H2, and its fake builds on the renamed one from H1 |
| E2.3 Members (`calcify-84c.3`) | Server | Contract, harness | Needs the stubs, the `admin` key and the event shapes. Its tests sign in a second person through the fixture H1 reshapes, and it rewrites `tests/test_api_events.py` after H1's rename has been through it |
| E2.5 List changes (`calcify-84c.5`) | Storage | Contract, harness, E2.1 | Next in its lane, and changes the same sync code as E2.1. Its tests use the fake's list methods from H1 and the calendar helpers from H2 |
| E2.2 Task mutations (`calcify-84c.2`) | Server | Contract, phase test, E2.1, E2.3, E2.4, E2.5 | Its handlers call `TaskWriter` and `assign`. It comes last, makes the phase test pass and removes the marker, so everything else must be merged |

Run order under the limit of three: the contract alone; then the harness and
E2.4; then the phase test, E2.1 and E2.3; then E2.5; then E2.2. The harness
sits ahead of E2.1 on the critical path. That costs two small stories and
saves the epics from editing `tests/support/` and shared test files at once.
The phase test is off the critical path.

Notes that bind the epic plans:

- **E2.1** gives the in-memory fake in `tests/support/task_store.py` the three
  write methods, with the same ETag and `NotFound` rules as 1.2, in its first
  story. The fake stands in for the store, so this is an agreed exception to
  lane ownership. It is limited to `tests/support/task_store.py` and
  `tests/test_task_store.py`: the rename of the old `delete` and its call
  sites in other test files is done in H1, before E2.1 starts.
- **E2.1** wires nothing into `calcify.api`: it ends at `TaskWriter`.
- **E2.1** tests the store's writes against the real CalDAV test server,
  including that an unmodeled property survives an update, that a write to an
  excluded list raises `NotFound` and sends nothing, and that the order of
  checks in 1.2 holds. They must pass on Radicale and Stalwart.
- **E2.1** changes the codec so that a write which changes the status removes
  `PERCENT-COMPLETE` (1.2), with codec tests for both directions: reopening an
  object that has `PERCENT-COMPLETE:100`, and completing one that has
  `PERCENT-COMPLETE:50`. A write that leaves the status alone keeps the line.
- **E2.3** owns every new event in `calcify.api`: its own `member.*` events and
  the mapping of list changes to `list.*`. It also edits design section 7 to
  add the member routes, as Dan decided on the epic.
- **E2.3** keeps a removed member's row, with a migration, and tests the rules
  in 1.3: a removed id is never given to another `sub`, and the same `sub`
  comes back with its id and name.
- **E2.4** is listed as Domain and Server in the breakdown. Its Domain part is
  `calcify.model.assignment`, and the epic closes when `assign` is merged. Its
  route behavior (1.3, Assignment) is written and tested in E2.2's handlers,
  and E2.2's plan carries those criteria.
- **E2.5** changes `calcify.state` and, if needed, `calcify.store` only. Its
  state tests add, rename and remove lists through the fake's methods from H1,
  and any store test of a renamed or removed list uses the calendar helpers
  from H2. It does not change `tests/support/`. If it finds a helper missing,
  that is a finding for triage, not a quiet edit.
- **E2.2** gives the api its `TaskWriter` through the `Context` and
  `calcify.app`, and updates `tests/test_api_stubs.py` as stubs become real.
  Its handler tests cover the order of refusals and the `null` rules in 1.3,
  including that a request with the wrong shape is 422 on an unknown task.

## 4. Choices the design leaves open

Made here so lanes don't choose differently. None changes the design.

- The config names the admin by member id, and the key is optional. The design
  says only that the config names the admin [6.9]. The trade-off: a member id
  is given to whoever first signs in with a username or name that produces it.
  If someone else's first sign-in produces `dana`, that person is the admin
  and the intended admin becomes `dana-2`. In a household the admin signs in
  first and checks `GET /me`. Naming the admin by the provider's `sub` would
  close the gap, at the cost of a config value nobody can read.
- The member routes are `GET /members`, `PATCH /members/{id}` and
  `DELETE /members/{id}`, and the admin can't remove themself. The design
  lists what the admin can do but no routes; E2.3 adds them to section 7.
- A removed member's id is retired, and the same person signing in again gets
  it back. The design says the id is stable and that the provider decides who
  may sign in, but not what removal does to either.
- An assignee set through calcify must be a current member (422 otherwise).
  The design says only that an unknown member is shown as unknown [3.1].
- `/complete` takes no `If-Match`, as in the design's table, so it follows the
  re-read and reapply rule [5.7]. A request with `If-Match` is never
  reapplied: the person decides again with the task as it now is.
- Completing a task that is not open, and reopening one that is not completed,
  return 409.
- **For Dan to see:** a finished one-off task can't be edited or deleted
  through calcify. The design says this for completed and skipped instances
  [5.5] and is silent on one-off tasks; this plan applies the same rule to
  them (1.3). So the only ways to get rid of a completed one-off task are to
  reopen it and then delete it, or to delete it in another client. The gain is
  one rule for every task and no finished task lost by a slip. If Dan would
  rather allow `DELETE` on a finished one-off task, it is a change to one
  check in `TaskWriter.delete` and one row in 1.3.
- A request whose shape is wrong is 422 before the task is looked up, and on
  member routes 403 comes before everything but 401 (1.3).
- A refused request with `If-Match` syncs the list at once, so the client has
  the current task and ETag without waiting for a poll.
- A status change removes `PERCENT-COMPLETE`. The design does not mention the
  property. Whether Reminders writes it is not checked, as phase 0 has not
  run.
- `GET /me` does not say whether the member is the admin. A client finds out
  from `GET /members`.

## 5. Refute findings and how they were handled

Two refute rounds. No finding changes the design.

### 5.1 Second round

| Finding | Handled |
| --- | --- |
| The phase test never checks what it needs from the CalDAV server | Accepted. The test reads the seeded object back before calcify starts and raises `CalDavServerError` if a property is missing. `tests/test_caldav_premises.py` checks each premise on Radicale and Stalwart (section 2). Story H2 owns the checks and P1 the read-back |
| The phase-test story is two PRs and holds both main lanes | Accepted. The harness is its own unit with stories H1 and H2. E2.1 and E2.3 wait on it, and only E2.2 waits on the phase test. E2.4 runs beside the harness, so three agents are enough (section 3) |
| E2.5's tests need test support that nothing provides | Accepted, by the first of the two options. H1 gives the fake its list methods and H2 gives `caldav_client` rename and delete for calendars. E2.5 still does not change `tests/support/` (section 3) |
| E2.1's rename of the fake's `delete` edits a file E2.3 works in | Accepted. The rename and all its call sites move to H1, which merges before both epics (sections 2 and 3) |
| The order of refusals does not place request-shape 422s | Accepted. 1.3 puts 422 for a wrong shape before 404, and 422 for `UnknownMember` and `UnwritableTask` last. It also gives the order for member routes |
| The rule for finished one-off tasks is a plan choice section 4 does not list | Accepted. Section 4 has the line, marked for Dan, with what follows from it and what changing it would take |

Splitting the harness into H1 and H2 goes one step past the finding, which
asked for one harness story. With the fake's list methods, the rename and the
server checks added, one story would again have been two PRs.

### 5.2 First round

| Finding | Handled |
| --- | --- |
| `PATCH` and `DELETE` on finished tasks conflict with design 5.5 | Accepted. Both return 409 on a task that is not open, for every task (1.3). `TaskWriter.delete` refuses a finished task with the new `WrongStatus` (1.1, 1.2). Step 7 checks it. The line in section 4 that claimed the design left this open is gone |
| No order between the `If-Match` check and the callable | Accepted. 1.2 fixes the order: held, then ETag, then the callable or the open check. 1.3 gives the matching order of status codes |
| `create` could write to an excluded list | Accepted. `State.create` raises `NotFound` for a list it does not hold, and the store raises `NotFound` for writes to a list it does not manage. Reads keep `StoreError` (1.2). E2.1 tests it on the real server |
| Reopen leaves `PERCENT-COMPLETE` in place | Accepted. A status change removes the line (1.2). E2.1 owns the codec change and its tests (section 3) |
| Removing a member frees the id | Accepted. The id is retired and returns only to the same `sub` (1.3). E2.3 owns the migration and tests, and step 11 checks the return. The admin trade-off is in section 4 |
| Phase test timing claims do not hold | Accepted. The poll is every 30 seconds, the claim is restated for steps 3 to 9 as a whole, step 6 passes in both orders, and step 10 waits one full interval (section 2) |
| Three parallel units share `tests/support` | Accepted. E2.1 and E2.3 wait on the unit that reshapes it, and E2.4 runs beside that unit. The second round moved this from the phase test to the harness unit, and the fake's rename with it (5.1) |
| The phase-test story cites an import check that does not exist | Accepted. The story adds the check as a test, and its criteria name step 1's missing event as the first failure (section 2) |
| Smaller gaps (a) `null` in `TaskPatch` | Accepted. 1.3 says what `null` does for each field; `summary` is 422 |
| (b) `DELETE` of an object already gone | Accepted. 412, stated in 1.2 and in the `DELETE` row |
| (c) E2.4 is one function | Accepted. The epic closes on `assign` alone (section 3) |
| (d) Light track for the contract | Kept light. The `admin` validation and the 401 cases stay in its criteria (1.5) |
