# Phase 1 plan: live read-only state

Phase epic: `calcify-num`. Date: 2026-12-29.

Goal (breakdown section 2): calcify syncs every task list into the local copy
and streams it. Nothing writes to CalDAV in this phase.

This file is binding for every story in phase 1, below the design doc and above
the per-epic plans and decision files. It fixes three things: the contract the
lanes build against, the phase test, and the order the epics start in. Epics
other than the contract are broken into stories later, by their own plans.

## 1. Contract

The contract is everything two lanes must agree on before they can work apart.
It is owned by the Domain lane and lands as the one story of `calcify-num.1`.
After that, a change to anything in this section is a Domain story, never an
edit made in passing by another lane.

### 1.1 Model types (`calcify.model`)

`calcify.model` is pure types and logic with no I/O (design section 8). Types
are frozen dataclasses (`@dataclass(frozen=True, slots=True)`), not Pydantic
models: Pydantic stays at the HTTP edge in `api/schemas.py`, and the api
converts between the two (that conversion is E1.7's work).

Id aliases, moved here from `api/schemas.py`, which imports them back:

| Alias | Type | Meaning |
| --- | --- | --- |
| `MemberId` | `str` | Stable member id, e.g. `dan`. Never changes, even on rename |
| `ListId` | `str` | The task list's collection name: the last segment of its CalDAV collection URL |
| `TaskUid` | `str` | The iCalendar `UID`. A task is identified by list and UID [4.2] |
| `TemplateId` | `str` | Id of a template in calcify's database. Unused until phase 3 |
| `ETag` | `str` | The CalDAV ETag of the task's object, quotes included, exactly as the server sent it |

Value types:

- `type DueDate = date | datetime`. A `date` is an all-day value. A `datetime`
  is always timezone-aware: the model never holds a naive one [4.1]. How the
  codec gets there from each form another client may write:
  - `TZID=...` with a zone `zoneinfo` knows: that zone.
  - UTC (`...Z`): UTC.
  - Floating (no `TZID`, no `Z`), or a `TZID` `zoneinfo` does not know: read
    as wall-clock time in the configured `caldav.floating_timezone` (1.5). The
    codec takes that zone as a parameter; it reads no config itself.
  - Writing a task back (phase 2) keeps the original `DUE` or `DTSTART` text
    when the field did not change, so a floating time stays floating in
    CalDAV. Keeping that text is the codec's and the store's job, not the
    model's. A field calcify does change is written with a `TZID`, as design
    4.1 says.

  The contract story puts this rule in the `DueDate` docstring, and E1.2's
  plan inherits it.

  The docstring also warns that `datetime` is a subclass of `date`:
  `isinstance(v, date)` and `case date():` are true for a timed value too. Code
  that tells the two apart tests for `datetime` first, or calls
  `is_all_day(v)` (below), which does. A wrong order silently turns a timed
  due into an all-day one, and the codec (E1.2), the api conversion (E1.7) and
  phase 3's schedules all branch on it.
- `TaskStatus(StrEnum)`: `NEEDS_ACTION = 'NEEDS-ACTION'`, `IN_PROCESS =
  'IN-PROCESS'`, `COMPLETED = 'COMPLETED'`, `CANCELLED = 'CANCELLED'`. Calcify
  only writes the three the design lists in 4.1, but other clients may write
  `IN-PROCESS`, which RFC 5545 allows on a VTODO, and reading must not lose it.
  A VTODO with no `STATUS` reads as `NEEDS_ACTION`.
- `Alarm`: `before_due: timedelta`. Set only for a VTODO with exactly one
  `VALARM` whose trigger is relative to `DUE`. Any other alarm shape reads as
  `alarm = None` in the model; the codec keeps the original `VALARM` untouched
  when it writes the task back (that write is phase 2's; the rule is fixed now
  so E1.2 builds for it).
- `TaskRemovedReason(StrEnum)`: `COMPLETED = 'completed'`, `SKIPPED =
  'skipped'`, `DELETED = 'deleted'` [7.1].

Entities:

```python
@dataclass(frozen=True, slots=True)
class Member:
    id: MemberId
    name: str

@dataclass(frozen=True, slots=True)
class TaskList:
    id: ListId
    name: str          # the collection's display name, or its id when it has none

@dataclass(frozen=True, slots=True)
class Task:
    list_id: ListId
    uid: TaskUid
    etag: ETag
    summary: str                         # '' when the VTODO has no SUMMARY
    description: str | None = None
    due: DueDate | None = None
    start: DueDate | None = None
    status: TaskStatus = TaskStatus.NEEDS_ACTION
    completed: datetime | None = None    # the COMPLETED timestamp, aware
    priority: int = 0                    # 0 undefined, 1 highest, 9 lowest
    categories: tuple[str, ...] = ()
    alarm: Alarm | None = None
    template_id: TemplateId | None = None   # X-CALCIFY-TEMPLATE; None is a one-off
    prev_uid: TaskUid | None = None         # X-CALCIFY-PREV
    assignee: MemberId | None = None        # X-CALCIFY-ASSIGNEE; None is unassigned
```

The fields match the existing `api/schemas.Task` one for one, by name and in
order, so the api's conversion is mechanical. A unit test in the contract story
checks it: the names from `dataclasses.fields(model.Task)` equal the keys of
`schemas.Task.model_fields`, in the same order. (The types differ where the
edge needs them to, such as `tuple` here and `list` in the schema; the test
compares names only.)

Pure functions, with unit tests in the contract story:

- `is_all_day(value: DueDate) -> bool`: false for a `datetime`, true for a
  plain `date`. It tests `datetime` first (see `DueDate`), and its tests cover
  both, including a `datetime` at midnight.
- `is_open(task) -> bool`: true unless `status` is `COMPLETED` or `CANCELLED`
  or `completed` is set. Some clients write a `COMPLETED` timestamp without a
  `STATUS`, and that task is done.
- `removal_reason(task) -> TaskRemovedReason`, for a task that is not open:
  `SKIPPED` for `CANCELLED`, otherwise `COMPLETED`. (`DELETED` comes from the
  object going away, which only the local copy can see.)

Changes the local copy publishes:

```python
@dataclass(frozen=True, slots=True)
class TaskUpserted:
    task: Task                 # always an open task

@dataclass(frozen=True, slots=True)
class TaskRemoved:
    list_id: ListId
    uid: TaskUid
    reason: TaskRemovedReason

type Change = TaskUpserted | TaskRemoved
```

The rules for which change a sync produces, comparing the incoming task with
the copy (E1.4 implements them):

| Before | After | Change |
| --- | --- | --- |
| absent or not open | open | `TaskUpserted` |
| open | open, different ETag | `TaskUpserted` |
| open | open, same ETag | none |
| open | not open | `TaskRemoved` with `removal_reason(after)` |
| open | object gone | `TaskRemoved` with `DELETED` |
| absent or not open | not open, or gone | none |

The copy holds every task, open or not (history in phase 4 needs the completed
ones); only open tasks reach the stream [7.1].

### 1.2 Ports (`calcify.model.ports`)

Two `typing.Protocol`s let lanes build against fakes. They live in
`calcify.model` because it is the one surface every lane shares (breakdown
section 3); dependencies still point down the module diagram.

**`CalendarStore`**: what `calcify.store` (E1.3) provides to `calcify.state`
(E1.4), and what E1.5's in-memory fake implements. Read side only; phase 2's
contract adds writes.

```python
@dataclass(frozen=True, slots=True)
class ListContents:
    tasks: tuple[Task, ...]        # every task in the list, open or not
    sync_token: str

@dataclass(frozen=True, slots=True)
class ListChanges:
    upserted: tuple[Task, ...]     # created or changed since the token
    removed: tuple[TaskUid, ...]   # deleted since the token
    sync_token: str

class SyncTokenRejected(Exception):
    """The server refused the sync token; the caller reloads the list in full [3]."""

class CalendarStore(Protocol):
    async def discover_lists(self) -> Sequence[TaskList]: ...
        # every collection on the account that can hold VTODOs, minus the config's exclusions
    async def load_list(self, list_id: ListId) -> ListContents: ...
    async def changes_since(self, list_id: ListId, sync_token: str) -> ListChanges: ...
        # raises SyncTokenRejected
```

The store decodes through the codec (store sits above codec in design 8), so
the port speaks in `Task`s, never in iCalendar text. How the store keeps each
object's original text for phase 2's byte-for-byte write-back is Storage's own
business and not part of the port.

**`TaskFeed`**: what `calcify.state` (E1.4) provides to `calcify.api` (E1.7).

```python
@dataclass(frozen=True, slots=True)
class OpenState:
    lists: tuple[TaskList, ...]
    tasks: tuple[Task, ...]        # every open task

class Subscription(Protocol):
    @property
    def state(self) -> OpenState: ...           # the open state at the moment of subscribing
    def __aiter__(self) -> AsyncIterator[Change]: ...   # every change after that moment, in order

class TaskFeed(Protocol):
    def subscribe(self) -> AbstractAsyncContextManager[Subscription]: ...
```

- The state and the start of the change stream are taken together, with no
  `await` between them, so a subscriber neither misses nor repeats a change.
- Each subscriber has a bounded queue. A subscriber that falls behind has its
  iteration ended; the client reconnects and gets a fresh snapshot, which the
  design already requires to work [7.1].
- Leaving the context manager unsubscribes.

### 1.3 Route shapes

Phase 1 implements these routes. Every other stub stays a stub. Every route
needs a session except `GET /auth/login` and `GET /auth/oidc/callback`; a
missing or unknown session returns `401` [7.4].

| Route | Success | Notes |
| --- | --- | --- |
| `GET /auth/login` | `302` to the provider's authorization endpoint | New. Authorization code flow, scope `openid profile`, with `state`, `nonce` and PKCE (`S256`). Replaces the `POST /auth/login` username and password stub, which contradicts OIDC-only sign-in [6.9] and is removed with `LoginRequest` |
| `GET /auth/oidc/callback?code&state` | `303` to `/`, sets the session cookie | Exists as a stub. A bad `state` or a failed code exchange returns `400` and sets no cookie. Creates the member on first sign-in |
| `POST /auth/logout` | `204`, clears the cookie | Deletes the session row. Exists as a stub |
| `GET /me` | `200`, body `Member` (`{"id", "name"}`) | Exists as a stub |
| `GET /events` | `200`, `text/event-stream` | Exists as a stub. Section 1.4 |

Sign-in details the phase test relies on:

- **Session cookie**: named `calcify_session`, `HttpOnly`, `SameSite=Strict`,
  `Path=/`, and `Secure` exactly when `server.public_url` is `https` [7.4]. The
  value is an opaque random token that names a row in the sessions table [6.9].
  How long a session lives is E1.6's call.
- **Login state**: the `state`, `nonce` and PKCE verifier between
  `/auth/login` and the callback are not kept in the `SameSite=Strict` session
  cookie, because a browser drops a Strict cookie on the provider's cross-site
  redirect back. E1.6 keeps them server-side or in a short-lived `Lax` cookie.
- **Members**: a member is found by the provider's issuer and `sub` [6.9]. On
  first sign-in calcify creates one: `id` is the `preferred_username` claim,
  lowercased, with every character outside `[a-z0-9-]` replaced by `-`, and a
  `-2`, `-3`, ... suffix if that id is taken; with no `preferred_username` it
  uses the `sub` the same way. `name` is the `name` claim, else
  `preferred_username`, else the id. The id never changes afterwards.
- **Redirect URI**: `{server.public_url}/auth/oidc/callback`.

### 1.4 Event shapes (`GET /events`)

Frames follow the SSE format: `event: <name>`, one `data:` line of compact
JSON, a blank line. No `id:` field, and `Last-Event-ID` is ignored [7.1]. A
keep-alive comment (`: keep-alive`) goes out about every 20 seconds. The
response carries `Cache-Control: no-cache`.

| Event | `data` | Wire schema in `api/schemas.py` |
| --- | --- | --- |
| `snapshot` | `{"members": [Member], "lists": [TaskList], "templates": [], "tasks": [Task]}`; `tasks` is every open task in every managed list | `Snapshot` (exists) |
| `task.upserted` | the whole `Task`, with its `etag` | `Task` (exists) |
| `task.removed` | `{"list_id", "uid", "reason"}` | `TaskRemoved` (exists) |

- `templates` is always `[]` in phase 1; there is no templates table until
  phase 3.
- `members` is every member in the database.
- `lists` comes from the local copy. Lists are discovered once at startup in
  phase 1; `list.*` events are phase 2 (E2.5). `member.*` and `template.*`
  events are not sent in phase 1.
- JSON values: an all-day `due` or `start` is `"YYYY-MM-DD"`; a timed one is
  ISO 8601 with its UTC offset, e.g. `"2026-12-31T09:00:00-08:00"`; `status`
  is the iCalendar value, e.g. `"NEEDS-ACTION"`. This is Pydantic's default
  JSON for the existing schemas.

The contract story makes `api/schemas.py` agree with 1.1: it imports the id
aliases, `TaskStatus` and `TaskRemovedReason` from `calcify.model` instead of
defining its own, gains `IN-PROCESS` through that import, and drops
`LoginRequest`. The Pydantic classes stay: they are the wire shapes.

### 1.5 Config file and process

The phase test starts calcify as a separate process, so how calcify is started
and configured is part of the contract.

- The `calcify` console script reads a TOML file whose path is in the
  `CALCIFY_CONFIG` environment variable, and serves on `server.host` and
  `server.port`.
- Startup (FastAPI lifespan) loads the config, opens the database, runs the
  first full sync and starts the change source before the server accepts a
  request. `SIGTERM` stops the change source and the server, and the process
  exits with code 0.
- Unknown keys are an error, so a typo fails at startup, and so is a
  `floating_timezone` that `zoneinfo` does not know. Each later phase adds
  keys (phase 2 adds the admin member [3.1]).

```toml
[server]
host = "127.0.0.1"
port = 8000
public_url = "http://127.0.0.1:8000"   # base of the OIDC redirect URI; https turns on Secure cookies
database = "/var/lib/calcify/calcify.sqlite3"

[caldav]
url = "https://dav.example.com/dav/calendars/household/"   # the account's calendar home
username = "household"
password = "app-password"
exclude_lists = []                     # list ids calcify leaves alone [3.2]
floating_timezone = "America/Los_Angeles"   # IANA zone a floating DUE or DTSTART is read in (1.1); required

[sync]
poll_interval_seconds = 30             # design 3 says 30 to 60; the phase test uses 2

[oidc]
issuer = "https://id.example.com"
client_id = "calcify"
client_secret = "secret"
```

Who parses what: `[caldav]` is read by `calcify.store` (E1.3), which passes
`floating_timezone` to the codec, `[sync]` by
`calcify.sources` (E1.4), `[oidc]` and `[server]` by the Server lane (E1.6),
and `calcify.app` (E1.8) reads the file and hands each part to its owner. The
section names and keys above are fixed; the classes that hold them are each
owner's choice.

## 2. Phase test

Breakdown section 2: "A member signs in through the test identity provider and
opens `/events`; the snapshot holds every open task. A task changed by a direct
CalDAV write, standing in for Reminders, arrives on the stream within one
poll."

### 2.1 Where it lives and how it runs

```bash
uv run pytest phase_tests/test_phase_1.py
```

- `phase_tests/` is its own suite, outside `tests/`, so the default `uv run
  pytest` (testpaths `tests`) never collects it. It fails until the phase is
  done, and it must not turn every PR red.
- `.github/workflows/phase.yml` runs the command above on push to `main` and
  on `workflow_dispatch`, never on `pull_request`. It is red on `main` until
  the phase gate by design. Lint and type checks cover `phase_tests/` from the
  first commit (add it to basedpyright's `include`).
- It drives calcify only over HTTP: calcify runs as a subprocess started from
  the `calcify` console script with `CALCIFY_CONFIG`. The test imports nothing
  from `calcify`. The only other things it talks to are the CalDAV server
  (directly, as Reminders would) and the test identity provider.

### 2.2 Harness

The phase-test unit is two stacked stories (3.1): S1 writes the helpers, S2
the phase test on top of them.

**S1, harness helpers:**

- Dev dependencies: Radicale and `joserfc`, with `uv.lock`.
  `tests/support/__init__.py` makes `tests.support` importable.
- `tests/support/radicale.py`: starts Radicale as a subprocess on a free port
  with a temporary storage folder and one htpasswd user, waits until it
  answers, and stops it. Helpers create a task list (`MKCALENDAR` with VTODO
  support) and `PUT` or `DELETE` a raw VTODO, returning the server's ETag.
  These helpers use plain HTTP, not calcify and not python-caldav, so the test
  is an independent client.
- `tests/support/oidc_provider.py`: the small test identity provider
  (breakdown E1.6 lists it; see 4). An in-process HTTP server on a free port
  with discovery, JWKS, an authorization endpoint and a token endpoint. It may
  wrap an existing mock-provider package if one installs on Python 3.15 and
  does every check below, or be hand-written on `joserfc`.
  - The authorization endpoint approves a preset user at once and redirects
    to `redirect_uri` with a code and the `state` it was given. It refuses an
    unknown `client_id`, a `response_type` other than `code`, or a request
    with no `code_challenge` or a `code_challenge_method` other than `S256`.
  - Each code is stored with its `client_id`, `redirect_uri`,
    `code_challenge` and `nonce`, and can be used once.
  - The token endpoint answers `400` (`invalid_grant` or `invalid_client`)
    and issues nothing for: a wrong or missing `code_verifier`; a
    `redirect_uri` that differs from the one the code was issued for; an
    unknown or reused code; a wrong or missing client secret. It accepts the
    client credentials by `client_secret_basic` or `client_secret_post`, since
    Authlib may send either, and discovery lists both.
  - On success it returns an RS256 ID token carrying `iss`, `aud`, `sub`,
    `nonce` (the one from the authorization request), `iat`, `exp`, `name` and
    `preferred_username`, signed with the key JWKS publishes.
- Self-tests in the default suite (`tests/`), so CI proves the harness on
  every PR even while the phase test is red: Radicale starts, takes a list and
  a VTODO, returns its ETag and stops; the provider's happy path yields a
  token that verifies against its JWKS with the right claims; and one test per
  refusal above.

**S2, the phase test, stacked on S1:**

- `tests/support/sse.py`: reads SSE frames from an `httpx` streaming response,
  with a per-read timeout so a missing event fails the test instead of hanging.
- `phase_tests/conftest.py`: starts Radicale and the identity provider, seeds
  the lists, writes the config file into a temporary folder (with
  `poll_interval_seconds = 2`, a `floating_timezone`, and a free port, never
  8000), starts calcify, and waits up to 30 seconds for `GET /me` to answer
  `401`. The wait stops early if the calcify process exits. If calcify never
  becomes ready, the fixture fails with a message that says so (the URL it
  polled, how long it waited, and the exit code if the process died) and
  prints calcify's captured output; pytest reports that as a setup error,
  which is expected while the phase is unbuilt. Calcify's output is also
  printed when a check fails. Teardown kills calcify whenever it is still
  running: when it never became ready, when a check failed, and when check 7
  left it running.
- `phase_tests/test_phase_1.py`: the checks in 2.3.
- `.github/workflows/phase.yml` (2.1), `phase_tests` added to basedpyright's
  `include`, and `pythonpath = ["."]` in the pytest options so `phase_tests`
  can import `tests.support`.

**How S2 fails before the phase is built.** On today's `main`, the `calcify`
console script ignores `CALCIFY_CONFIG` and runs uvicorn on `0.0.0.0:8000`,
and `GET /me` raises `NotImplementedError`. So calcify never answers on the
port the conftest chose, and the phase test fails in the conftest's readiness
wait, as a setup error with the message and output above. Once calcify honours
the config (E1.8, or earlier if a story touches startup), it fails at the
first check that the built code does not yet pass, check 1 onward. Both are
the expected red state. What S2 must never do is fail with an import or
collection error: the suite collects, every check is reached once calcify
answers, and a failure says which check or which wait failed. The process it
started on port 8000 on `main` is killed in teardown like any other.

### 2.3 What it checks

Seed data, written directly to Radicale before calcify starts:

- List `home`: an open task with an all-day `DUE`; an open task with a timed
  `DUE` and a `TZID`; an open task with `X-CALCIFY-ASSIGNEE:alice` and an
  unknown `X-OTHER-CLIENT` property; one `COMPLETED` task; one `CANCELLED`
  task.
- List `errands`: one open task.
- List `archive`, named in `exclude_lists`: one open task.

Checks, in order:

1. Without a session, `GET /events` and `GET /me` return `401`.
2. Sign-in: `GET /auth/login` redirects to the identity provider, which
   redirects to `/auth/oidc/callback`; the callback answers `303` and sets
   `calcify_session` with `HttpOnly` and `SameSite=Strict`. `GET /me` then
   returns `{"id": "alice", "name": "Alice"}` for the preset user (`sub`
   `alice-sub`, `preferred_username` `alice`, `name` `Alice`).
3. `GET /events` returns `200` with `text/event-stream`, and its first event
   is `snapshot`:
   - `tasks` holds exactly the four open tasks of `home` and `errands`, by
     `(list_id, uid)`: no completed, cancelled or `archive` task.
   - The all-day task's `due` is a date string; the timed task's `due` is an
     ISO 8601 time with an offset that names the same instant as the seeded
     one; the assigned task has `"assignee": "alice"`; every task's `etag` is
     the ETag Radicale returned for it.
   - `lists` holds `home` and `errands` and not `archive`; `members` holds
     alice; `templates` is `[]`.
4. On that same open stream, each of these direct CalDAV writes arrives within
   one poll, meaning within `poll_interval_seconds + 5` seconds of the write:
   - Changing an open task's `SUMMARY` gives `task.upserted` with the new
     summary and the new ETag.
   - Creating a task gives `task.upserted` for it.
   - Setting a task `STATUS:COMPLETED` gives `task.removed` with reason
     `completed`.
   - Deleting a task gives `task.removed` with reason `deleted`.
5. A second `GET /events` opens with a snapshot that reflects all four writes.
6. `POST /auth/logout` returns `204`; `GET /me` then returns `401`.
7. Shutdown with a stream open: sign in again, open a fresh `GET /events` and
   read its snapshot, then send `SIGTERM` while that stream is still open.
   Calcify exits with code 0 within 10 seconds, and the stream ends cleanly
   within the same 10 seconds: reading it reaches the end of the response
   body, with no read timeout and no protocol error such as an unterminated
   chunked body. A browser tab
   nearly always holds `/events` open, and uvicorn's graceful shutdown waits
   for in-flight responses, so a shutdown that does not end the streams would
   hang in real use.

Not in the phase test, because each epic's own tests cover it more cheaply:
the 20-second keep-alive (E1.7, with an injected interval), sync-token expiry
and full reload (E1.3), and codec round-trips (E1.2).

## 3. Epics, lanes and order

The phase starts with two units in parallel: the contract and the phase test.
Every epic waits on the contract. Within a lane, each unit waits on the one
before it.

| Unit | Lane | Waits on | Why |
| --- | --- | --- | --- |
| `calcify-num.1` E1.1 Phase contract | Domain | nothing | Section 1: everything else builds on these types and ports |
| `phase-test` | Ops | nothing | It drives calcify only over HTTP and the config file, both fixed in this README, so it needs no code from the contract and is written first, as breakdown section 4 asks |
| `calcify-num.2` E1.2 Codec | Storage | contract | It decodes VTODOs into `calcify.model.Task` |
| `calcify-num.5` E1.5 CalDAV test server | Ops | contract, phase-test | Its fake store implements `CalendarStore` from the contract, and its Radicale fixture and CI service build on the launcher phase-test S1 brings. It technically needs only S1, but waits on the whole unit; section 6, finding 2 says why and what that costs |
| `calcify-num.3` E1.3 CalDAV store and sync | Storage | E1.2, E1.5 | It decodes through the codec (previous in its lane), and breakdown section 5 asks for the test server first so sync is tested against a real CalDAV server from its first PR |
| `calcify-num.4` E1.4 Local copy and change feed | Storage | E1.3 | The copy fills itself through the store, and polling drives the store's sync |
| `calcify-num.6` E1.6 OIDC sign-in | Server | contract, phase-test | It serves the contract's routes and `Member`, and its sign-in tests sign in through the identity provider phase-test S1 brings. Round 1 had it wait on the contract alone, with a story-level blocks link on S1; that link does not work in the runner (section 6, finding 2), so it waits on the whole unit |
| `calcify-num.7` E1.7 Event stream | Server | E1.6 | `/events` needs the session check and the members table; it works against a fake `TaskFeed`, so it does not wait on E1.4 |
| `calcify-num.8` E1.8 Startup wiring | Server | E1.7, E1.4 | It wires the real local copy, store and polling source into the app, so it needs both lanes' finished work; the phase test passes once it merges |

The Storage chain (E1.2, E1.3, E1.4) is the critical path, as breakdown
section 5 says; the Server lane runs beside it against fakes and meets it in
E1.8. While phase-test is open, the contract and E1.2 run beside it; E1.3
(through E1.5) and E1.6 start once it has merged. That wait is accepted
(section 6, finding 2).

### 3.1 The two units planned here

**Contract (`calcify-num.1`, Domain, light).** One story: section 1 as code.
`calcify.model` with the types, functions and ports of 1.1 and 1.2, including
the `DueDate` docstring with the floating-time rule and the
`datetime`-subclasses-`date` warning; `api/schemas.py` and `api/auth.py`
reconciled per 1.3 and 1.4 (the `GET /auth/login` stub replaces `POST
/auth/login`); `tests/test_api_stubs.py` updated to match. Unit tests for
`is_all_day`, `is_open` and `removal_reason`, and the field-name test that
holds `model.Task` and `schemas.Task` together. No behaviour beyond those three
functions.

**Phase test (`phase-test`, Ops, full, parent `calcify-num`).** Two stacked
stories, both full track, because the harness decides what "done" means for
the whole phase and a weak check would pass a broken phase:

- **S1, harness helpers**: the S1 part of 2.2, with its self-tests.
- **S2, phase test**: the S2 part of 2.2 and the checks of 2.3, stacked on S1.
  It fails until E1.8 merges: first in the readiness wait, later at a check,
  never at import or collection (2.2, "How S2 fails before the phase is
  built").

## 4. Changes from the breakdown, and shared files

- **The test identity provider moves from E1.6 to the phase-test story.** The
  lane table gives tests and tooling to Ops, and the phase test, which is
  written first, cannot sign in without it. E1.6 uses it.
- **`POST /auth/login` and `LoginRequest` go.** The stubs predate the decision
  for OIDC-only sign-in [6.9, breakdown 7 item 1]; `GET /auth/login` starts
  sign-in instead. Design 7.3 names only the callback and logout; starting a
  code flow needs a route, and this adds no new behaviour beyond what 6.9
  describes.
- **`TaskStatus` gains `IN-PROCESS`** for reading other clients' tasks (1.1).
  Calcify still writes only the three statuses in design 4.1.
- **`caldav.floating_timezone` is a new config key** (1.1, 1.5). Design 4.1
  covers only what calcify writes, always with a timezone; reading another
  client's floating time needs a zone, and a configured one keeps the result
  the same on every host. No design change.
- **Shared files.** `pyproject.toml` and `uv.lock` change in several lanes as
  each adds its dependencies (Radicale and `joserfc` in phase-test, `icalendar`
  in E1.2, `caldav` in E1.3, Authlib and the database libraries in E1.6). A
  conflict in `uv.lock` is resolved by merging `main` and re-running `uv lock`,
  never by hand. `tests/test_api_stubs.py` loses cases as the Server lane
  implements routes; only Server stories and the contract touch it.

## 5. Refute findings, round 1

None of the four needed a design change.

1. **The phase-test story was too big for one PR. Accepted.** It is now two
   stacked full-track stories (2.2, 3.1): S1 the Radicale launcher, the
   identity provider, their self-tests and the dependencies; S2 `sse.py`, the
   conftest, `test_phase_1.py`, `phase.yml` and the basedpyright and pytest
   settings. On scheduling: unit-level ordering can only name whole units, so
   E1.5 still waits on the whole phase-test unit (it is next in the Ops lane,
   which forces that anyway). E1.6 no longer waits on phase-test at all; its
   plan puts a beads blocks link from its sign-in story to S1, so the Server
   lane starts right after the contract with its database story. *(The E1.6
   part is reversed in round 2, finding 2: the runner stops a blocked story
   instead of waiting for it.)*
2. **The identity provider had to refuse bad PKCE, redirect URI and client
   credentials. Accepted.** The provider stores `code_challenge`,
   `redirect_uri`, `client_id` and `nonce` with each one-use code, and its
   token endpoint refuses a wrong or missing verifier, a mismatched redirect
   URI, a reused or unknown code, and wrong or missing client credentials,
   taking both `client_secret_basic` and `client_secret_post`. Each refusal
   has a self-test in `tests/` (2.2, S1).
3. **Check 7 had to send `SIGTERM` with an `/events` stream open.
   Accepted.** Check 7 now opens a fresh stream, reads its snapshot, sends
   `SIGTERM` with it open, and asserts exit code 0 and a cleanly ended stream
   within 10 seconds (2.3).
4. **The floating-time rule for `DueDate` contradicted itself. Accepted.**
   1.1 now says how each form is read: a known `TZID` in that zone, UTC as
   UTC, and a floating time (or an unknown `TZID`) as wall-clock time in the
   new required `caldav.floating_timezone` key (1.5), which the store passes
   to the codec. An unchanged field keeps its original text on write-back.
   The rule goes in the `DueDate` docstring and the contract story's
   acceptance, so E1.2 inherits it.

## 6. Refute findings, round 2

None of the three needed a design change.

1. **S2 could not "fail at a check" against today's `main`. Accepted.** On
   `main` the console script ignores `CALCIFY_CONFIG` and serves on
   `0.0.0.0:8000`, so calcify never answers on the conftest's port and the
   readiness wait times out as a setup error. S2's acceptance now expects
   exactly that: the test fails in the readiness wait with a clear message and
   calcify's captured output, or at a check once calcify answers, and never
   with an import or collection error. The wait also stops early if the
   process exits, and teardown kills calcify whenever it is still running,
   including when it never became ready (2.2, 3.1).
2. **E1.3 waits on S2 through E1.5. Delay accepted, stated plainly; and the
   round-1 E1.6 fix is reversed.** A story-level blocks link from E1.5 to S1,
   as suggested, does not work in this workflow: when a story starts, the
   runner (`.claude/workflows/phase.js`, `buildStory`) stops it and escalates
   if anything other than its stack parent blocks it. It does not wait. The
   workflow also requires each unit to wait on the previous unit in its lane,
   so E1.5 lists phase-test anyway. The same check breaks round 1's fix for E1.6: if the sign-in story
   started before S1 merged, it would be stopped, not delayed. So E1.5 and
   E1.6 both wait on the whole phase-test unit (section 3). The cost: E1.3
   and E1.6 start only after S2 merges. The contract and E1.2 (a full-track
   codec epic with round-trip tests) run beside phase-test the whole time, so
   on the Storage chain the extra wait is the part of phase-test that outlasts
   contract plus E1.2, if any. Breakdown sections 4 and 5 ask for the phase
   test first and for E1.5 before E1.3, and this order keeps both. Splitting
   S1 into its own unit would remove the wait, but the workflow allows only
   the contract and phase-test units to be planned here.
3. **`DueDate` should warn that `datetime` subclasses `date`, and the
   field-for-field match with `schemas.Task` had no check. Accepted.** The
   `DueDate` docstring now states the rule (test for `datetime` first), the
   model gains `is_all_day(value)` with unit tests that include a `datetime`
   at midnight, and a unit test compares the field names of `model.Task` with
   `schemas.Task.model_fields`, in order (1.1, 3.1).
