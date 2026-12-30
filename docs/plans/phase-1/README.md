# Phase 1 plan: live read-only state

Phase epic: `calcify-num`. Date: 2026-12-29.

Calcify syncs every task list into its local copy and streams the open tasks to
signed-in members. Nothing in this phase writes to CalDAV.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
and above the epic plans and decisions files. It settles the contract between
lanes, the phase test, and the order epics start in. Each epic plans its own
stories later. Numbers in brackets are design sections.

## 1. Contract

The Domain lane owns everything in this section. It lands as one story under
`calcify-num.1`. After that, only a Domain change may alter it; another lane
that needs a change asks for one.

### 1.1 Model types

`calcify.model` holds pure types with no I/O [8]. They are frozen, slotted
dataclasses. Pydantic models stay in `calcify.api.schemas` as wire shapes, and
the api converts model objects to them (E1.7).

**`calcify.model.tasks`**

| Type | Shape |
| --- | --- |
| `MemberId`, `ListId`, `TaskUid`, `TemplateId`, `ETag` | The `str` aliases now in `api/schemas.py`, moved here |
| `DueDate` | `date` or timezone-aware `datetime`. No model object ever holds a naive datetime. Separate from the wire `DueDate`, which stays in `api/schemas.py` (1.5) |
| `TaskStatus` | The existing enum, moved here: `NEEDS-ACTION`, `COMPLETED`, `CANCELLED` |
| `CalendarDuration` | `days: int`, `seconds: int`: whole calendar days, held apart from elapsed time. One sign for both. In `calcify.model.duration` |
| `Alarm` | `before_due: CalendarDuration` |
| `Task` | The same field names and meanings as the wire `Task` in `api/schemas.py`, with `categories` as a tuple. Property `is_open` is true when the status is `NEEDS-ACTION` |
| `TaskList` | `id: ListId`, `name: str` |
| `Member` | `id: MemberId`, `name: str` |

Rules the types can't express:

- `ListId` is the last path segment of the list's collection URL, URL-decoded.
  It is stable when a list is renamed, and it is what `exclude_lists` names.
- `ETag` is exactly what the server sent, quotes included.
- `MemberId` is minted once, at first sign-in, matches `[a-z0-9-]+` and never
  changes. That keeps it safe as a property value [4.3].
- A task whose `STATUS` is missing is open, unless it has `COMPLETED`, which
  makes it completed. `IN-PROCESS` is open.
- A time written by another client with no usable timezone is read in the
  configured `timezone` (1.4).
- An alarm that can't be expressed as an offset before the due date reads as no
  alarm. It stays untouched in the VTODO.

**`calcify.model.changes`**: what the local copy publishes.

| Type | Fields |
| --- | --- |
| `TaskAdded` | `task` |
| `TaskUpdated` | `before`, `after` |
| `TaskDeleted` | `task`, as last seen |
| `TaskChange` | The union of the three |

These describe every task, open or not. The phase 3 reactor needs that
comparison [3]; the event stream narrows it to open tasks (1.3).

### 1.2 Seams between lanes

`calcify.model.ports` holds the two protocols that let lanes work against
fakes.

```python
class TaskStore(Protocol):
    """Implemented by calcify.store and by the in-memory fake. Used by calcify.state."""

    async def lists(self) -> Sequence[TaskList]: ...
    async def load(self, list_id: ListId) -> FullSync: ...
    async def sync(self, list_id: ListId, token: SyncToken) -> FullSync | DeltaSync: ...


class TaskFeed(Protocol):
    """Implemented by calcify.state. Used by calcify.api."""

    def subscribe(self) -> AbstractAsyncContextManager[Subscription]: ...
```

| Type | Fields |
| --- | --- |
| `SyncToken` | `str` alias, opaque outside the store |
| `FullSync` | `tasks`, `token`: everything in the list, replacing what was held |
| `DeltaSync` | `upserted` (tasks), `removed` (UIDs), `token` |
| `Subscription` | `lists`, `open_tasks`, `changes` (an async iterator of `TaskChange`) |
| `StoreError` | Exception: the server could not be reached or gave an unusable answer |

- `lists` leaves out excluded lists and collections that can't hold tasks.
- When the server refuses a token, `sync` does the full reload itself and
  returns a `FullSync`. The caller never sees the refusal.
- A store is stateful. A sync report names a deleted object by its href, which
  need not contain the UID, so the store keeps a map from href to UID, filled
  by its earlier `load` and `sync` calls, and fills `removed` from it.
- A token is valid only for the store instance that issued it. Given any other
  token, `sync` returns a `FullSync`. The in-memory fake does the same. Tokens
  are therefore never saved across restarts.
- One object that can't be read is logged and left out. It doesn't fail its
  list.
- After a `StoreError` the local copy keeps what it had and the next poll tries
  again.
- `lists`, `open_tasks` and `changes` in a subscription are taken at one
  moment: no change is missed or repeated between them.
- A subscriber that falls too far behind has its `changes` ended. The stream
  then closes and the client reconnects for a fresh snapshot.

### 1.3 Routes and events

| Route | Without a session | With a session |
| --- | --- | --- |
| `GET /auth/login` | 302 to the identity provider | Same |
| `GET /auth/oidc/callback` | On success, sets the session cookie and redirects (302) to `/`. On a provider error, or a bad or missing `state` or `code`, 400 and no session | Same |
| `POST /auth/logout` | 401 | 204: deletes the session row and clears the cookie |
| `GET /me` | 401 | 200, `Member` |
| `GET /events` | 401 | 200, `text/event-stream` |
| Every other route in the api | 401 | Unchanged stubs in this phase |

- `GET /auth/login` replaces the stub `POST /auth/login` and its
  `LoginRequest`, because sign-in is OIDC only [6.9].
- `GET /` stays open: it will serve the front end, and tests use it to see that
  the server is up. FastAPI's own docs pages also stay open, as they hold no
  household data.
- The session cookie is `calcify_session`: `HttpOnly`, `SameSite=Strict`,
  `Path=/`, and `Secure` when `public_url` is https [7.4].
- The state kept between login and callback goes in a separate short-lived
  cookie that is `HttpOnly` and `SameSite=Lax`. The callback arrives from the
  provider's site, so a `Strict` cookie would not be sent with it.

Events this phase sends, each as one `event:` line and one `data:` line of JSON,
with no `id:` [7.1]:

| Event | Data |
| --- | --- |
| `snapshot` | `members`, `lists`, `templates` (always `[]` until phase 3), `tasks` (every open task) |
| `task.upserted` | The whole wire `Task`, with its ETag |
| `task.removed` | `list_id`, `uid`, `reason` |

The stubs in `api/schemas.py` already have these shapes; `TaskRemovedReason`
moves to the model beside `TaskStatus`. An SSE comment goes out about every 20
seconds.

How a change becomes an event (E1.7 implements this):

| Change | Event |
| --- | --- |
| `TaskAdded`, open | `task.upserted` |
| `TaskUpdated`, open after | `task.upserted`, whether or not it was open before |
| `TaskUpdated`, open to completed | `task.removed`, `completed` |
| `TaskUpdated`, open to cancelled | `task.removed`, `skipped` |
| `TaskDeleted`, was open | `task.removed`, `deleted` |
| Anything else | None |

Left for phase 2: `member.*` events (E2.3) and `list.*` events (E2.5). Until
then, new members and lists show up in later snapshots; lists are discovered at
startup only.

### 1.4 Config file

A TOML file named by the environment variable `CALCIFY_CONFIG`. Every key
without a default is required, and an unknown key is an error.

```toml
database = "/var/lib/calcify/calcify.db"
public_url = "https://calcify.example"  # the redirect URI is this + /auth/oidc/callback
timezone = "America/Los_Angeles"        # for times other clients write without a zone

[caldav]
url = "https://dav.example/"
username = "household"
password = "..."
exclude_lists = []                      # list ids; default none
poll_interval_seconds = 45              # default 45; 30 to 60 is the normal range [3]

[oidc]
issuer = "https://id.example"
client_id = "calcify"
client_secret = "..."
```

`calcify.model.config` holds the matching dataclasses `Config`, `CalDavConfig`
and `OidcConfig`, with secrets kept out of their `repr`. Modules receive the
part they need. Only `calcify.app` loads the file [8]. `poll_interval_seconds`
accepts anything from 1 up, so tests can poll quickly. The admin member is
added with the routes that use it, in phase 2.

**Starting calcify.** The listen address is not in the config file; it is given
to uvicorn. This command starts calcify today and must keep working throughout
the phase; until E1.8 the app ignores `CALCIFY_CONFIG`:

```bash
CALCIFY_CONFIG=/path/to/calcify.toml uvicorn calcify.app:app --host 127.0.0.1 --port 8123
```

- `calcify.app:app` stays a module-level FastAPI app.
- Importing `calcify.app` reads no config and opens nothing, because
  `tests/test_api_stubs.py` imports `app` directly. The config is loaded in the
  app's lifespan startup.
- If startup fails, for example on a missing or invalid config, the process
  exits with a non-zero status.
- Whoever starts calcify makes `public_url` match the address it is reached on.
- The `calcify` script keeps its fixed `0.0.0.0:8000` in this phase, and tests
  don't use it.

### 1.5 The contract story

One light-track story under `calcify-num.1`. It adds the types above, makes
`api/schemas.py` import what moves, and swaps the login stub. It has no
behavior beyond `is_open`: the loader, codec, sync and event mapping belong to
their epics.

Only these move from `api/schemas.py` to the model: `MemberId`, `ListId`,
`TaskUid`, `TemplateId`, `ETag`, `TaskStatus` and `TaskRemovedReason`.
Everything else there stays, including the wire `DueDate`
(`AwareDatetime | date`). The model's `DueDate` must not be used in a wire
shape: it can't use Pydantic, so the API would start accepting times without a
timezone, and the OpenAPI schema would not show the difference. A test pins
this: a `PATCH` with `"due": "2026-12-31T09:00:00"` returns 422. The time must
not be midnight, which Pydantic reads as a plain date.

Two wire rules apply to these shapes:

- A length of time that describes calendar behavior (`Alarm.before_due`,
  `AfterCompletionSchedule.interval`, `OffsetDue.offset`) is a
  `CalendarDuration`, sent as an ISO 8601 duration string such as `P1DT2H`.
  Days (and weeks) are calendar days and the time part is exact. Years, months
  and fractions are rejected.
- Times hold whole seconds: the schemas truncate a fraction, and don't round.

## 2. Phase test

`phase_tests/test_phase_1.py`, in its own suite beside `tests/`. Run it with:

```bash
uv run pytest phase_tests/test_phase_1.py --runxfail
```

It starts the CalDAV test server, a test identity provider and calcify, each as
a separate server. It drives calcify only over HTTP and never imports the
`calcify` package. Lists and tasks are written to the CalDAV server by plain
HTTP requests, standing in for Reminders. Calcify polls every 10 seconds.

The harness picks a free port, writes a config file whose `public_url` is
`http://127.0.0.1:<port>`, and starts calcify as a subprocess with the command
in 1.4 on that port.

Seeded before calcify starts:

- Two task lists, one excluded task list, and one calendar that holds only
  events.
- Open tasks in both lists: one with only a title, one with an all-day due
  date, one with a timed due date and timezone, and one with all three
  `X-CALCIFY-*` properties.
- One completed task, one cancelled task, and one open task in the excluded
  list.
- The task that step 4 deletes is stored under a file name that differs from
  its UID, so a store that guesses the UID from the href fails.

Steps:

1. `GET /me` and `GET /events` without a session return 401.
2. A member signs in through the identity provider, starting at
   `GET /auth/login`. The session cookie is `HttpOnly` and `SameSite=Strict`,
   and `GET /me` returns the member with the provider's name.
3. `GET /events` opens with a `snapshot` holding exactly the two lists, exactly
   the open tasks in them with the seeded field values, the member, and no
   templates.
4. With the stream open, direct CalDAV writes edit one task, create one,
   complete one, cancel one and delete one. Within 15 seconds of the last write
   (one poll plus time to sync, and less than two polls), the stream delivers
   exactly the matching events: two `task.upserted`, the edited one with its
   new ETag, and three `task.removed` with reasons `completed`, `skipped` and
   `deleted`.
5. A second connection starts with a `snapshot` that matches the state after
   those writes.
6. After `POST /auth/logout`, `GET /me` with the old cookie returns 401.

**Failing until the phase is done.** The test is marked
`xfail(strict=True, raises=AssertionError)` and `test.yml` runs
`uv run pytest phase_tests`, so it runs on every PR without turning CI red.
Anything calcify does wrong, including not starting, must surface as an
`AssertionError`; a broken test server or harness raises something else and
does fail CI. When a story makes the test pass, strict mode turns CI red until
that story removes the marker. That is expected in E1.8, and removing the
marker there is an agreed exception to lane ownership. `--runxfail` ignores the
marker, so the gate command can't pass on an expected failure.

**Local gates.** The same story adds `uv run pytest phase_tests` to the end
gates in `.claude/review-loop.md`, which must match `test.yml`. Plain
`uv run pytest` still collects only `tests/`. Without this, a broken harness or
an unexpected pass would first show up as a red CI round.

**Identity provider.** The PyPI package `oidc-provider-mock`, as a dev
dependency behind an `identity_provider` fixture. It installs and its CLI runs
on Python 3.15 on aarch64; no sign-in has been run against it yet. The
breakdown lists the test provider under E1.6, but the phase test comes first
and needs it, so the phase-test story adds the fixture and E1.6 reuses it.

**Shared fixtures.** Fixtures both suites use live in `tests/support/` and are
registered from a root `conftest.py`. E1.5 adds `caldav_server`, which gives a
URL, username and password for an account with no task lists.

## 3. Epics, lanes and order

| Unit | Lane | Waits on | Why |
| --- | --- | --- | --- |
| E1.1 Phase contract (`calcify-num.1`) | Domain | Nothing | Everything else builds on its types |
| E1.5 CalDAV test server (`calcify-num.5`) | Ops | E1.1 | The in-memory fake implements `TaskStore`. First in its lane because the phase test and E1.3 both need the server |
| Phase test (`phase-test`) | Ops | E1.1, E1.5 | Follows the contract's routes and config, and uses the `caldav_server` fixture |
| E1.2 Codec (`calcify-num.2`) | Storage | E1.1 | Converts to and from the model `Task`. Runs beside the Ops work, so the critical path isn't held up |
| E1.3 CalDAV store and sync (`calcify-num.3`) | Storage | E1.1, E1.2, E1.5 | Decodes with the codec, and is tested against a real CalDAV server from its first PR |
| E1.4 Local copy and change feed (`calcify-num.4`) | Storage | E1.1, E1.3, E1.5 | Next in its lane; unit tests use the fake store |
| E1.6 OIDC sign-in (`calcify-num.6`) | Server | E1.1, phase test | Tests sign in through the `identity_provider` fixture. The wait doesn't lengthen the phase, since E1.7 waits on the Storage lane anyway |
| E1.7 Event stream (`calcify-num.7`) | Server | E1.1, E1.4, E1.6 | Needs the feed, the session check, and members for the snapshot |
| E1.8 Startup wiring (`calcify-num.8`) | Server | E1.1, E1.3, E1.4, E1.7 | Joins every module, so it comes last and makes the phase test pass |

Notes that bind the epic plans:

- **E1.3** writes the config loader, as the breakdown says, in a new
  `src/calcify/config.py`. It counts as part of `calcify.app` in the design's
  diagram: only `app` imports it, and the Server lane owns it afterwards.
- **E1.5** also provides the Stalwart run for the phase gate (breakdown section
  7, item 4): a documented command that runs the CalDAV-backed tests, the phase
  test included, against Stalwart. Pull requests use Radicale only.
- **E1.6** puts the session check on every route in 1.3, so it also updates
  `tests/test_api_stubs.py` to call the remaining stubs signed in.
- **E1.8** serves nothing until the first full sync has finished, so no
  snapshot is ever partial. It keeps the start command and import rule in 1.4.
- E1.2's samples captured from Reminders depend on phase 0 (E0.2). If they
  don't exist yet, E1.2 uses hand-written samples and files a bead to add the
  captured ones.

## 4. Choices the design leaves open

Made here so lanes don't choose differently. None changes the design.

- `GET /auth/login` starts sign-in. The design names only the callback and
  logout [7.3].
- Times without a timezone are read in a configured `timezone`. The design says
  only that calcify always writes one [4.1].
- `public_url`, `timezone` and `poll_interval_seconds` join the settings listed
  in [3.1].
- A subscriber that falls behind is disconnected rather than buffered without
  limit, relying on the reconnect rule in [7.1].

## 5. Refute findings and how each was handled

All four were accepted. None changes the design.

| Finding | Handled |
| --- | --- |
| The contract never says how calcify is started or on which address it listens | 1.4 pins the uvicorn command, keeps `calcify.app:app` importable without a config, and says when the config is loaded. Section 2 has the harness use that command, and section 3 binds E1.8 to it |
| The contract story is ambiguous about `DueDate` | 1.5 lists exactly what moves and keeps the wire `DueDate` in `api/schemas.py`. The story has a criterion that a timed due date without a timezone returns 422. Checked on main: it does today |
| The end gates would fall out of step with CI | Section 2 has the phase-test story add the phase suite to the end gates, with a criterion for it |
| The source of the UIDs in `DeltaSync.removed` is not stated | 1.2 says the store keeps an href-to-UID map and that tokens belong to the store instance that issued them. The phase test deletes a task whose file name differs from its UID |
