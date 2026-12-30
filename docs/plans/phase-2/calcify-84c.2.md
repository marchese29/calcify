# E2.2 Task mutations: epic plan

Epic: `calcify-84c.2` (lane Server). Date: 2026-12-30.

This epic makes five task routes real: create, edit, complete, reopen and
delete. Assigning and claiming are the edit route with an `assignee`. A stale
ETag is 412. Completing and reopening run nothing yet, because templates arrive
in phase 3. It is the last epic of the phase: its last story makes the phase
test pass and removes the marker. Numbers in brackets are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
and the [phase plan](README.md). It follows the phase plan's 1.2 ("The local
copy"), 1.3 ("Task routes") and the E2.2 and E2.4 notes in its section 3. The
five files in `docs/decisions/phase-2/` bind it; section 10 lists the rules
that reach this epic.

**Base.** It is planned against `origin/main` at `2629ea6`, which has the
contract story, the harness, the phase test and epics E2.1, E2.3, E2.4 and
E2.5. When this plan was written the local `main` of the main checkout was at
`8036671`, eleven commits behind (all of E2.5). The run fast-forwards local
`main` before it cuts S1's worktree; the fast-forward is clean.

## 1. Stories

They land in this order, each stacked on the last.

| Key | Story | Track | Stacked on |
| --- | --- | --- | --- |
| S1 | Give the api its task writer | light | main |
| S2 | Create a task | full | S1 |
| S3 | Edit, assign and claim a task | full | S2 |
| S4 | Complete and reopen a task | full | S3 |
| S5 | Delete a task, and pass the phase test | full | S4 |

S1 is light: one new field of `Context` and the two lines that build it. S2 to
S5 are full. S2 decides how every refusal of the write path becomes a status
code, S3 decides what a `PATCH` body means field by field, S4 holds the two
status changes and the one write that is reapplied, and S5 closes the phase.

The order follows the steps of the phase test. After each story the test stops
later (section 8), on Radicale and on Stalwart, so a story that breaks an
earlier step shows at once. Two routes do not get their phase-test steps in
their own story: `/reopen` (step 8) and `DELETE` (steps 7 and 9) first run in
S5, because step 7 ends with a `DELETE`. S4 therefore runs complete and reopen
against both real servers in its own tests (S4, criterion 17), and S5 owns
whatever step 8 still finds.

**Files this epic may touch.** The Server lane owns `api`, `db` and `app`.

- `src/calcify/api/`: `context.py`, `tasks.py`, `schemas.py` (`TaskPatch`
  only), and one new module for what the task handlers share. `wire.py` is
  not in the list: it stays model to wire only (section 3, "From the wire to
  the model").
- `src/calcify/app.py`: the one statement that builds the `Context`.
- `tests/conftest.py`: the one statement of the `attached` fixture that builds
  the `Context`. The fixture is this lane's own (E2.3 plan, section 1).
- `tests/test_api_stubs.py`, `tests/test_api_schemas.py`, a new
  `tests/test_api_tasks.py`, a new `tests/test_api_tasks_caldav.py`, and
  `tests/support/api.py`.
- `README.md`: the "Status" paragraph only. Each of S2 to S5 brings it up to
  date for the routes it makes real. On `origin/main` it is already behind for
  the member routes, and S2 corrects that too.
- `phase_tests/test_phase_2.py`: the `xfail` marker only (S5). This is the
  agreed exception to lane ownership (phase plan, section 2).

Not `calcify.model`, `calcify.state`, `calcify.store`, `calcify.codec`,
`calcify.db`, the rest of `phase_tests/`, `tests/state/`, `tests/store/`,
`tests/support/task_store.py`, or `docs/design/`. The design's 7.2 already has
every row this epic serves. If a story finds it needs a file outside this
list, that is a finding for triage, not a quiet edit.

## 2. What the breakdown lists, and where each part lives

| Breakdown or phase plan line | Where it is done |
| --- | --- |
| `POST /lists/{list}/tasks` [7.2] | S2 |
| `PATCH`, with 412 on a stale ETag [7.2] | S3 |
| Assigning and claiming through `assign` [6.3] (E2.4's route part) | S2 for `POST`, S3 for `PATCH` and the claim |
| An unknown assignee id is sent on the wire unchanged [3.1] (handed over by the E2.4 plan, section 2) | `api/wire.py` already does it, but no test has a case for it. S3, criterion 13, checks that a `PATCH` which leaves `assignee` out keeps the id and that the event for that change carries it |
| `/complete` and `/reopen` [7.2] | S4 |
| `DELETE`, with `If-Match` [7.2] | S5 |
| The api gets its `TaskWriter` through the `Context` and `calcify.app` | S1 |
| `TaskPatch` refuses `"summary": null` when the body is validated | S3 |
| `tests/test_api_stubs.py` is updated as stubs become real | Each of S2 to S5, for its own routes |
| The README's Status paragraph is current | Each of S2 to S5, for its own routes |
| Stalwart on every PR (breakdown decision 4) | CI's `stalwart` job, and the stop-point criterion of each of S2 to S5, which runs the phase test with `--runxfail` on both servers (section 8) |
| The order of refusals and the `null` rules are tested | S2 to S5, for their own routes |
| The phase test passes and the marker goes | S5 |
| `PERCENT-COMPLETE`, unmodeled properties, the sync after a refusal, the reapply | Already merged in E2.1. Nothing to do here but call `TaskWriter` |
| The 6.7 rules for un-completing and deleting an instance | Phase 3. An instance is treated like any open task |

## 3. How the handlers are built

These hold for S2 to S5.

**One table of refusals.** A new module in `calcify.api` turns what
`TaskWriter` and `assign` raise into answers. No handler in `tasks.py` writes
its own `try` and `except` for these:

| Raised | Answer |
| --- | --- |
| `NotFound` | 404 |
| `Conflict`, on a route that takes `If-Match` | 412 |
| `Conflict`, on a route that takes none (`POST`, `/complete`) | 409 |
| `WrongStatus` | 409 |
| `UnknownMember`, `UnwritableTask` | 422 |
| `StoreError` | 502 |

- It names `UnknownMember` and `UnwritableTask`, never `ValueError`. The
  `ValueError` the local copy raises for a callable that changes the UID is a
  bug in calcify and stays a 500.
- The answer's body is FastAPI's `{"detail": "<message>"}`, with the
  exception's message. Tests assert the status, not the text.
- S2 writes the module with every row. S3 to S5 use it and do not change it.

**The checks stay in the write path.** A handler does not look a task up
before it writes. It calls `TaskWriter` once and the order of refusals in the
phase plan (1.3) falls out of the order of checks in 1.2: held (404), then the
ETag (412), then the callable (409 or 422), then the store (422 for
`UnwritableTask`, 412 or 502). Section 9 has the one exception, in `POST`.

**The callables.** Each change is a plain function from the held task to the
changed task, with no I/O, and is tested through its route.

- A callable may be called more than once (the reapply in `/complete`), so
  everything it needs is read before `TaskWriter` is called: the members, the
  time.
- Within a callable the status check comes first. A `PATCH` on a finished task
  is 409 whatever its body, also with an unknown assignee (section 9).

**From the wire to the model.** Building a model `Task` from a `TaskCreate`,
and applying a `TaskPatch` to a held task, live in the new module or in
`tasks.py`. They do not go in `api/wire.py`, which keeps its one direction,
model to wire, and is not touched by this epic.

**Members.** The current members are `context.database.members()`, read once
per request. A removed member is not among them.

**Routes ask for the context with `AttachedContext`** (decision of
`calcify-84c.3`).

**How the tests run.** `tests/test_api_tasks.py` runs each test in one event
loop with a `State` over an `InMemoryTaskStore` that has lists, attached as
both `feed` and `writer`. So a test can send requests, hold a subscription to
the `State`, and act as another client through the fake's `put` and `remove`.
S2 writes this set-up, in the test file or in `tests/support/api.py`, and the
later stories use it. It does not rewrite `tests/test_api_events.py`.

"The store holds" in a criterion means what `InMemoryTaskStore.load` returns.
"A subscriber gets" means a `Change` read from `State.subscribe`. The mapping
from a `Change` to a stream event is phase 1's and is not tested again, with
one exception: S3, criterion 13, for an assignee that names no member.

**The phase test on both servers.** The marker is `xfail(strict=True,
raises=AssertionError)`, so without `--runxfail` an `AssertionError` at any
step counts as the expected failure, and CI's two jobs stay green whatever
step fails. Until the marker goes, each of S2 to S4 therefore runs
`uv run pytest phase_tests/test_phase_2.py --runxfail` on Radicale and again
with `--caldav-server=stalwart`, and the test must stop at the same request on
both (section 8 says which). The implementer's report gives the failing
request of each run. Without Docker the criterion is not met and the story is
not reported as done.

## 4. S1: Give the api its task writer

`Context` gains the `TaskWriter`. No route changes behavior.

**Rules.**

- `Context` has a new field `writer: TaskWriter`, with no default, beside
  `feed`. A default would let a context be built without one.
- `calcify.app` and the `attached` fixture pass the same `State` as `feed` and
  as `writer`.
- Every other test derives its context with `replace` and needs no change.

**Files.** `src/calcify/api/context.py`, `src/calcify/app.py`,
`tests/conftest.py`, `tests/test_api_tasks.py` (new, one test).

**Acceptance criteria.**

1. `uv run basedpyright` passes: `State` is accepted where `Context` asks for
   a `TaskWriter`, with no cast and no ignore.
2. In `tests/test_api_tasks.py`, `attached.writer.create` for a task in a list
   the copy does not hold raises `NotFound`. That shows the fixture attaches a
   real local copy, not a stand-in.
3. Every test that passed before still passes, with no assertion changed.
4. `uv run pytest phase_tests` passes: the phase 2 test still fails as
   expected.

**Checks.** The scoped checks and end gates in `.claude/review-loop.md`. The
Stalwart gate does not apply; CI runs it.

## 5. S2: Create a task

`POST /lists/{list}/tasks` stores a one-off task. This story also writes the
table of refusals (section 3) and the test set-up.

**Rules.**

- The task is built from the `TaskCreate`: the list from the path, a random
  UUID (version 4, as a string) as UID [5.6], status open, no completion time,
  no template and no previous instance. `categories` keeps its order.
- An `assignee` goes through `assign` with the current members. `null` or no
  `assignee` leaves the task unassigned and can't be refused.
- Success is 201 with a `WriteResult`: the list, the UID and the ETag of the
  task `TaskWriter.create` returned.
- A list the copy does not hold is 404. That covers an unknown list, an
  excluded list and a list that has gone away.
- **404 before 422.** A request with an unknown assignee to an unknown list is
  404 (phase plan 1.3). `assign` runs before anything is sent, so on
  `UnknownMember` the handler asks the feed whether it holds the list, and
  answers 404 if not (section 9, choice 1).
- `UnwritableTask` from the store is 422 and nothing is stored.
- A `Conflict` from `create` is 409 (section 9, choice 2). `StoreError` is 502.
- A body that is not a valid `TaskCreate` is 422 before the list is looked up,
  as FastAPI answers today.

**Files.** `src/calcify/api/tasks.py`, the new refusals module,
`tests/test_api_tasks.py`, `tests/test_api_tasks_caldav.py` (new),
`tests/test_api_stubs.py`, `tests/support/api.py` if the set-up goes there,
`README.md` (the Status paragraph).

**Acceptance criteria.** In `tests/test_api_tasks.py` unless another file is
named.

1. A `POST` with every field of `TaskCreate` set returns 201 and a
   `WriteResult` with the path's list. The store holds one task with that UID
   and ETag whose every modeled field equals what was sent, with status open,
   no completion time and no template.
2. A subscriber gets one `TaskAdded` with that task, and it is there when the
   response arrives.
3. The UID parses as a version 4 UUID, and two identical requests give two
   different UIDs and two tasks.
4. A `POST` with only a summary stores an unassigned task with no due date,
   priority 0 and no categories.
5. An `assignee` that is a current member is stored. One that names no member
   is 422, and so is the id of a removed member. Each time the store holds
   nothing new.
6. An unknown list is 404 and the store holds nothing new.
7. An unknown list with an unknown assignee is 404.
8. An unknown list with a body that is not valid (no summary, an unknown
   field, a priority of 10, a due time without a timezone) is 422.
9. Without a session the route is 401, also with a body that is not valid.
   With a dead session it is 401.
10. With a store whose `create` raises `UnwritableTask`, the answer is 422.
    With one that raises `StoreError` it is 502, and with one that raises
    `Conflict` it is 409. In each case no subscriber gets a change.
11. The table of refusals is tested on its own, with one case per row of
    section 3, including that `Conflict` gives 412 or 409 by the kind of
    route. A `ValueError` that is neither of the two named is not turned into
    an answer.
12. In `tests/test_api_tasks_caldav.py`, with the CalDAV store on the
    `caldav_server` fixture behind the app: a `POST` with an alarm and no due
    date is 422 and the calendar holds no object. A `POST` with a summary and
    a timed due date is 201, and the ETag returned is the ETag a direct `GET`
    of the object gives.
13. In `tests/test_api_tasks_caldav.py`, same set-up: a `POST` with every
    field of `TaskCreate` set (a description, a due time with a fixed offset
    that is not UTC, a start, a priority, two categories, an alarm and an
    assignee who is a member) is 201. The task the CalDAV store then loads for
    that UID has every modeled field equal to what was sent, the due and start
    times compared as instants and the categories in the order sent. The
    object's lines, read directly, have one `VALARM` and
    `X-CALCIFY-ASSIGNEE` with the member's id.
14. In `tests/test_api_stubs.py` the `POST` case moves from `CASES` to
    `IMPLEMENTED`, and `test_every_route_has_a_case` passes.
15. The README's Status paragraph names the member routes and
    `POST /lists/{list}/tasks` as implemented, and no longer says every other
    handler raises `NotImplementedError`.
16. `uv run pytest phase_tests/test_phase_2.py --runxfail` fails at step 4's
    `PATCH` (`PATCH /lists/home/tasks/water-plants gave 500`), not earlier,
    on Radicale and with `--caldav-server=stalwart`. `uv run pytest
    phase_tests` passes on both.

**Checks.** The scoped checks and end gates. The Stalwart gate applies:
criteria 12, 13 and 16 need it.

## 6. S3: Edit, assign and claim a task

`PATCH /lists/{list}/tasks/{uid}` changes fields of an open task.

**Rules.**

- **`TaskPatch`.** `"summary": null` is refused when the body is validated, so
  it is 422 before the task is looked up. A summary that is absent is still
  allowed. The schema says which fields a body named, so the handler can tell
  an absent field from a `null` one; it does not compare with defaults.
- **What a body means.** A field that is absent is kept. A value replaces the
  field. `null` clears it: `description`, `due`, `start`, `alarm` and
  `assignee` become unset, `priority` becomes 0 and `categories` becomes
  empty.
- A `PATCH` can't change the status, completion time, UID, list, template or
  previous instance: `TaskPatch` has no such fields, and an unknown field is
  422.
- **Assignee.** When `assignee` is in the body, the task goes through `assign`
  with the current members. `null` unassigns and can't be refused. When it is
  absent `assign` is not called, so a task whose assignee names no member
  keeps that id through an edit [3.1].
- **Claiming** is this route with the member's own id. Nothing in the handler
  is special to it, and a member may assign a task to anyone or take one from
  anyone [6.3].
- **Finished tasks.** The callable raises `WrongStatus` for a task that is not
  open, before it reads the body's fields [5.5].
- The handler calls `TaskWriter.change` with the header's `If-Match`.
  Success is 200 with a `WriteResult` of the returned task.
- A body that changes nothing, `{}` included, is 200 with the ETag the task
  already had. Nothing is written and nothing is published.
- `If-Match` is compared as an exact string. `*`, a weak tag and a list of
  tags are not understood and are 412 (section 9, choice 3).

**Files.** `src/calcify/api/schemas.py` (`TaskPatch`),
`src/calcify/api/tasks.py`, `tests/test_api_tasks.py`,
`tests/test_api_tasks_caldav.py`, `tests/test_api_schemas.py`,
`tests/test_api_stubs.py`, `README.md` (the Status paragraph).

**Acceptance criteria.** In `tests/test_api_tasks.py` unless another file is
named.

1. A `PATCH` of `summary` returns 200 with a new ETag. The store holds the new
   summary and every other field as it was. A subscriber gets one
   `TaskUpdated`.
2. Each field of `TaskPatch` set to a value replaces that field and no other.
   One test per field or one parametrized test whose cases share their set-up.
3. `null` for `description`, `due`, `start`, `alarm` and `assignee` unsets the
   field; `null` for `priority` gives 0; `null` for `categories` gives none.
   The task starts with every field set.
4. In `tests/test_api_schemas.py`: `TaskPatch` refuses `{"summary": null}`,
   accepts `{}` and accepts `{"summary": "x"}`.
5. `{"summary": null}` on an unknown task is 422. So is a body with an unknown
   field, and a request with no `If-Match`.
6. An unknown list, and an unknown UID in a known list, are 404.
7. A stale `If-Match` is 412, and the store holds the task unchanged. The held
   ETag without its quotes, with a `W/` prefix, and `*` are each 412.
8. A stale `If-Match` with an unknown assignee is 412. A stale `If-Match` on a
   completed task is 412.
9. On a completed task and on a cancelled task, a `PATCH` with the current
   ETag is 409, also when its body names an unknown assignee. The store holds
   the task unchanged.
10. An assignee that names no member is 422, and so is the id of a removed
    member.
11. **Claim.** Two members hold the same ETag of an unassigned task. The first
    `PATCH {"assignee": "<own id>"}` is 200. The second, with the same ETag,
    is 412, and the store holds the first member as assignee.
12. A member can assign a task to another member, take a task that is
    assigned to someone else, and unassign with `null`.
13. A task whose assignee names no member: a `PATCH` of its summary is 200 and
    the store still holds that assignee id. The subscriber's `TaskUpdated`
    carries the id, and `change_event` of that change is a `task.upserted`
    whose `assignee` is the id, unchanged. A `PATCH` that sets the same
    unknown id again is 422.
14. `{}` with the current ETag is 200 with that same ETag. So is a body that
    sets a field to the value it has. No subscriber gets a change and the
    store's task has the ETag it had.
15. **Another client got there first.** Another client changes the task in the
    store (`put`) and the copy has not synced. A `PATCH` with the ETag the
    copy holds is 412. A subscriber gets one `TaskUpdated` carrying the other
    client's task, and the store holds the other client's task untouched.
16. With a store whose `update` raises `UnwritableTask` the answer is 422, and
    with `StoreError` it is 502.
17. In `tests/test_api_tasks_caldav.py`: a task with a due date and an alarm,
    written directly with a property calcify does not model. A `PATCH` with
    `{"due": null}` is 422 and the object's lines are as they were. A `PATCH`
    of the summary is 200, the ETag returned is the ETag a direct `GET` gives,
    and the unmodeled line is still there.
18. Without a session, and with a dead session, the route is 401.
19. `test_due_time_without_a_timezone_is_rejected` in
    `tests/test_api_schemas.py` passes unchanged. In `tests/test_api_stubs.py`
    the `PATCH` case moves to `IMPLEMENTED`.
20. The README's Status paragraph names `PATCH` as implemented.
21. `uv run pytest phase_tests/test_phase_2.py --runxfail` fails at step 7's
    first `/complete` (`POST /lists/home/tasks/<uid>/complete gave 500`), not
    earlier, on Radicale and with `--caldav-server=stalwart`. So steps 4, 5
    and 6 pass on both. `uv run pytest phase_tests` passes on both.

**Checks.** The scoped checks and end gates. The Stalwart gate applies:
criteria 17 and 21 need it.

## 7. S4: Complete and reopen a task

`POST .../complete` and `POST .../reopen`. Neither runs a template: nothing is
created or deleted beside the one task.

**Rules.**

- **A clock.** `Context` gains `clock`, which gives the time in seconds since
  the epoch and defaults to `time.time`, the same shape `Database` takes. A
  test sets it with `replace`. `calcify.app` and the fixture do not change.
- **Complete.** The callable raises `WrongStatus` unless the task is open.
  Otherwise it sets the status to completed and the completion time to the
  request's time, in UTC and whole seconds. The time is read once per request,
  so a reapplied change carries the same time.
- `/complete` calls `TaskWriter.change` with `if_match=None`. An `If-Match`
  header on the request is ignored, also a stale one. A `Conflict` after the
  third refusal is 409. A task that is gone is 404.
- **Reopen.** The callable raises `WrongStatus` unless the task is completed,
  so an open task and a cancelled task are 409. Otherwise it sets the status
  to open and clears the completion time. Every other field, the assignee
  included, is kept.
- `/reopen` calls `TaskWriter.change` with the header's `If-Match`, and is
  never reapplied. A stale ETag is 412 before the status is looked at.
- Both return 200 with a `WriteResult` of the returned task.

**Files.** `src/calcify/api/context.py`, `src/calcify/api/tasks.py`,
`tests/test_api_tasks.py`, `tests/test_api_tasks_caldav.py`,
`tests/test_api_stubs.py`, `README.md` (the Status paragraph).

**Acceptance criteria.** In `tests/test_api_tasks.py` unless another file is
named.

1. `/complete` on an open task is 200 with a new ETag. The store holds it as
   completed, with the clock's time as completion time, in UTC, and every
   other field as it was. A subscriber gets one `TaskUpdated` from open to
   completed.
2. With the clock at a time with a fraction of a second, the completion time
   stored has none.
3. `/complete` on a completed task and on a cancelled task is 409, and the
   store holds the task unchanged, completion time included.
4. `/complete` with a stale `If-Match` header on an open task is 200.
5. **The reapply.** Another client changes the summary in the store and the
   copy has not synced. `/complete` is 200, and the store holds a completed
   task with the other client's summary.
6. Another client completes the task in the store and the copy has not
   synced: `/complete` is 409. Another client deletes it: `/complete` is 404.
7. With a store that refuses every update, `/complete` is 409 and the store
   was asked three times.
8. `/complete` on an unknown list or UID is 404.
9. `/reopen` on a completed task with its ETag is 200 with a new ETag. The
   store holds it open with no completion time and the assignee it had. A
   subscriber gets one `TaskUpdated` from completed to open.
10. `/reopen` on an open task and on a cancelled task, each with the current
    ETag, is 409. The store holds the task unchanged.
11. `/reopen` with a stale `If-Match` is 412 on a completed task, and 412 on a
    task that is open again. That is step 8's second reopen.
12. `/reopen` with no `If-Match` is 422, also on an unknown task. With one, an
    unknown list or UID is 404.
13. Complete, reopen and complete again, each with what the last returned
    where an ETag is needed: all 200, and the second completion time is the
    clock's time at the second completion.
14. With a store whose `update` raises `StoreError`, each route is 502.
15. Without a session, and with a dead session, each route is 401.
16. In `tests/test_api_stubs.py` both cases move to `IMPLEMENTED`. The reopen
    row of `test_a_route_has_its_shapes` passes unchanged.
17. In `tests/test_api_tasks_caldav.py`, with the CalDAV store on the
    `caldav_server` fixture behind the app: a task with an assignee and a
    property calcify does not model, written directly. `/complete` is 200, the
    ETag returned is the ETag a direct `GET` gives, and the object's lines
    have `STATUS:COMPLETED` and a `COMPLETED` line. `/reopen` with that ETag
    is 200, the ETag returned is again the one a direct `GET` gives, and the
    lines have neither `STATUS:COMPLETED` nor a `COMPLETED` line. The
    assignee line and the unmodeled line are there after each. A second
    `/reopen` with the completed ETag is 412. This is what step 8 asks, run
    in this story on both servers, since the phase test does not reach step 8
    until S5.
18. The README's Status paragraph names `/complete` and `/reopen` as
    implemented.
19. `uv run pytest phase_tests/test_phase_2.py --runxfail` fails in step 7, at
    the `DELETE` on the completed task (the line that expects 409; `DELETE
    /lists/home/tasks/<uid> gave 500`), not earlier, on Radicale and with
    `--caldav-server=stalwart`. So the first `/complete`, the `task.removed`
    event, the object's `STATUS` and `COMPLETED` lines, the second
    `/complete` (409) and the `PATCH` (409) pass on both. `DELETE` stays a
    stub in this story: its 409 is S5's. `uv run pytest phase_tests` passes
    on both.

**Checks.** The scoped checks and end gates. The Stalwart gate applies:
criteria 17 and 19 need it.

## 8. S5: Delete a task, and pass the phase test

`DELETE /lists/{list}/tasks/{uid}`, then the phase's last step.

**Rules.**

- The handler calls `TaskWriter.delete` with the header's `If-Match`. Success
  is 204 with no body.
- A task that is not open is 409 [5.5]. `TaskWriter.delete` makes that check;
  the handler adds none.
- A stale ETag is 412. So is a task another client already deleted while the
  copy still holds it: the store refuses, the copy syncs, and the answer is
  412 although the task is now gone (phase plan 1.3). A second `DELETE` after
  that is 404.
- Deleting an open instance deletes that task and nothing else. Design 6.7
  wants no more for a delete.
- **The marker.** The `xfail` marker and its reason leave
  `phase_tests/test_phase_2.py`. Nothing else in that file changes. If the
  test still fails, on either server, the cause is found before anything is
  changed: a fault in this lane's handlers is fixed here, and a fault anywhere
  else is a finding for triage. Step 8 (reopen) first runs in this story, so
  a reopen fault it finds is fixed here, in S4's handler.
- **README.** The "Status" paragraph names `DELETE` as implemented and says
  which handlers still raise `NotImplementedError`.

**Where the phase test stops, story by story.** With `--runxfail`, on
Radicale and on Stalwart alike:

| After | First failure | Steps that first run |
| --- | --- | --- |
| S1 | Step 3, `POST` (expects 201) | None new |
| S2 | Step 4, `PATCH` (expects 200) | 3 |
| S3 | Step 7, the first `/complete` (expects 200) | 4, 5, 6 |
| S4 | Step 7, `DELETE` on the completed task (expects 409) | 7 up to that line |
| S5 | None | The rest of 7, and 8 to 12 |

Each stop is a stub answering 500 where the test expects another status, so
the failure message names the method and URL. A stop at any other request, or
a different stop on the two servers, fails the story's criterion.

**Files.** `src/calcify/api/tasks.py`, `tests/test_api_tasks.py`,
`tests/test_api_stubs.py`, `phase_tests/test_phase_2.py` (the marker),
`README.md` (the Status paragraph).

**Acceptance criteria.** In `tests/test_api_tasks.py` unless another file is
named.

1. `DELETE` on an open task with its ETag is 204 with an empty body. The store
   no longer holds the task. A subscriber gets one `TaskDeleted`.
2. A stale `If-Match` is 412 and the store still holds the task.
3. On a completed task and on a cancelled task, with the current ETag, it is
   409 and the store still holds the task. With a stale ETag it is 412.
4. No `If-Match` is 422, also on an unknown task. With one, an unknown list or
   UID is 404.
5. Another client deletes the task in the store (`remove`) and the copy has
   not synced. `DELETE` with the ETag the copy holds is 412, and a subscriber
   gets one `TaskDeleted`. The same request again is 404.
6. Another client changes the task and the copy has not synced: `DELETE` with
   the ETag the copy holds is 412, the store still holds the other client's
   task, and a subscriber gets one `TaskUpdated`.
7. An open task with a template id is deleted like any other: 204, and the
   store holds one task fewer and no new one.
8. With a store whose `delete` raises `StoreError` the answer is 502 and the
   copy still holds the task.
9. Without a session, and with a dead session, the route is 401.
10. In `tests/test_api_stubs.py` the `DELETE` case moves to `IMPLEMENTED`. The
    cases left are postpone, skip, history and the template routes. The
    README's Status paragraph names `DELETE` as implemented and those as the
    handlers that still raise `NotImplementedError`.
11. `phase_tests/test_phase_2.py` has no `xfail` marker, and its diff is the
    marker alone.
12. `uv run pytest phase_tests/test_phase_2.py --runxfail` passes on Radicale
    and with `--caldav-server=stalwart`.
13. `uv run pytest phase_tests` passes on both servers, the phase 1 test
    included.

**Checks.** The scoped checks and end gates. The Stalwart gate applies. If
Docker is not available the story is not reported as done: criterion 12 is the
phase's gate.

## 9. Choices this plan makes

The phase plan leaves these open. None changes the design or the contract.

1. **How `POST` puts 404 before an unknown assignee.** `TaskWriter` has no
   call that says whether a list is held, and `assign` must run before
   `create` can. So only when `assign` raises `UnknownMember`, the handler
   takes a subscription from `context.feed`, reads its `lists` and leaves it.
   The list not among them is 404; otherwise 422. An ordinary `POST` never
   subscribes. A list that goes away between that look and the answer gives
   422 where 404 was right, and no harm. The other way is a new method on a
   port, which is the Domain lane's and not open to this epic.
2. **A `Conflict` on `POST` is 409.** The phase plan gives `Conflict` 412 with
   `If-Match` and 409 on `/complete`, and no row for `POST`. It can only mean
   the new UUID was already taken, which is not expected to happen. The rule
   "409 on a route that takes no `If-Match`" covers it, and nothing retries.
3. **`If-Match` is one exact ETag.** `*`, weak tags and lists are not parsed.
   They never equal a held ETag, so they are 412. Calcify's client sends back
   exactly what it was given.
4. **A finished task is 409 before the body is judged.** Between `WrongStatus`
   and `UnknownMember` the phase plan gives no order. Status first means a
   finished task always answers the same way.
5. **A `PATCH` that changes nothing is 200 with the old ETag.** The phase plan
   says the local copy writes nothing then; this says what the route answers.
6. **The completion time is read once per request, from a clock on the
   `Context`.** A reapplied completion carries the time the member asked, not
   the time of the third attempt.
7. **`/complete` answers 409 on the third refusal** and does not say why. The
   stream is current by then (E2.1 plan, choice 11).
8. **Refusals carry the exception's message as `detail`.** The messages name
   UIDs, list ids, ETags and member ids, which the signed-in member can
   already see. No message carries a credential: `StoreError` messages were
   reviewed for that in E2.1.
9. **Two test files hit a real CalDAV server.** The fake stores anything, so
   only a real store shows that an unwritable request is 422 and leaves the
   object alone, that a `POST` with every field survives the real codec, and
   that complete and reopen write and clear the `STATUS` and `COMPLETED`
   lines. The phase test does not reach the first two, and reaches reopen
   only in S5.
10. **The handler docstrings** that speak of templates (`complete_task`,
    `delete_task`) are reworded to what the route does now.
11. **Complete and reopen stay before delete.** The other order (delete
    third, then complete, reopen and the marker together) would make every
    story stop at its own next route, but it would leave three routes and the
    marker in one last PR, and give `DELETE` no phase-test run in its own
    story. This order runs steps 3 to 7 story by story, and covers the one
    gap (reopen) with S4's criterion 17.
12. **The stop-point runs are the implementer's, not CI's.** CI's workflow
    files are not this lane's, and its jobs run the phase tests without
    `--runxfail`. So the both-servers stop point is a criterion the
    implementer runs and reports, and the reviewer checks the report. It ends
    with S5, when the marker goes and CI's `stalwart` job runs the test for
    real.
13. **The wire-to-model conversion is not in `api/wire.py`.** That module
    reads as one direction. The conversions are used only by the task
    handlers and sit with them.

## 10. Decisions that bind this epic

From `docs/decisions/phase-2/`:

- A route asks for the context with `AttachedContext`; no router keeps its own
  alias (`calcify-84c.3`).
- A parametrized test does not branch on its parameter. Cases that need
  different set-up are separate tests (`calcify-84c.1`).
- A test's name claims only what its assertions check (`calcify-84c.5`).
- Where the plan says what a stream or subscription holds, the test asserts
  its content and does not discard it (`calcify-84c.3`).
- A test that a store write fails for another reason than a conflict must
  reach the write (`calcify-84c.1`). Here: the store that raises `StoreError`
  or `UnwritableTask` raises it from the write method, with the list loaded
  and the task held.
- `tests/support/api.sign_in` goes round the member changes, so it is called
  only while no stream is open (`calcify-84c.3`). The task tests open no HTTP
  stream.
- A check that a field is `null` requires the key to be present
  (`phase-test`). It applies where a test reads a response body.
- Nothing in `phase_tests/` imports `calcify`.

The deferred items in those files (the shared queue class, the phase tests'
shared config writer, the list made again at the same URL) are not this
epic's.

## 11. Not in this epic

- Postpone, skip, history and the template routes. They stay stubs.
- Running a template's actions on completion, and the un-completing and
  deleting rules of 6.7. Phase 3.
- Any change to `TaskWriter`, `assign` or the wire shapes other than
  `TaskPatch`'s summary.
- Saying in a refusal which field was wrong in a form a client can parse.
- A `Location` header on 201. The contract has none.
- Closing the phase epic. The phase gate does that.
- Any change to `.github/workflows/`. CI keeps running the phase tests
  without `--runxfail`.

## 12. Refute findings, and how each was handled

The first draft of this plan was refuted. Nothing below changes the design or
the contract.

| Finding | Handled |
| --- | --- |
| S4's stop point was wrong: after S4 the phase test stops at step 7's `DELETE` on the completed task, not step 9's | Accepted, by correcting the text and keeping the order. S4's criterion (now 19) and the table in section 8 name step 7's `DELETE`, and S4 says `DELETE` stays a stub. Section 1 no longer claims every route gets its steps in its own story. Step 8 first runs in S5, and S5's marker rule says it owns a reopen fault found there. To keep reopen from waiting three PRs for a real server, S4 gained criterion 17: complete, reopen and the stale second reopen against the CalDAV store on both servers. The swapped order was declined (section 9, choice 11) |
| The `xfail` marker hides Stalwart-only failures in steps 3 to 8 until S5, and S4 skipped the Stalwart gate | Accepted. S2 (16), S3 (21) and S4 (19) each run the phase test with `--runxfail` on Radicale and on Stalwart and must stop at the same request. Section 3 says why and that the story is not done without Docker. The Stalwart gate now applies to S4. Section 9, choice 12, says why this is the implementer's run and not a CI change |
| Unknown assignee on the wire: E2.4's hand-over was not picked up | Accepted. S3, criterion 13, now asserts that the `TaskUpdated` carries the unknown id and that its event is a `task.upserted` with that id. Sections 2 and 3 say so |
| README stale from S2 to S4 | Accepted. Each of S2 to S5 edits the Status paragraph for its own routes (S2-15, S3-20, S4-18, S5-10), and S2 also corrects it for the member routes. The claim about phase 1 is gone |
| Thin real-server coverage of `POST` | Accepted. S2, criterion 13: a `POST` with every field against the CalDAV store, read back through the store and directly |
| Where the wire-to-model conversion lives | Settled: in the new module or `tasks.py`, not `api/wire.py` (sections 1 and 3, and choice 13) |
