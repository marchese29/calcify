# E1.5 CalDAV test server: epic plan

Epic: `calcify-num.5`. Lane: Ops. Date: 2026-12-29.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
and the [phase plan](README.md). It gives the other lanes three things to test
against: a real CalDAV server on every PR, an in-memory `TaskStore`, and the
same tests run against Stalwart at the phase gate.

## 1. Stories

They land in this order. S1 is first because the phase test and E1.3 both wait
for it. S3 is last because it is the likeliest to hit trouble, and nothing in
the stack should wait on it.

| Key | Story | Track |
| --- | --- | --- |
| S1 | Radicale behind a `caldav_server` fixture | Full |
| S2 | In-memory fake task store | Full |
| S3 | Run the CalDAV-backed tests against Stalwart | Full |

Files this epic may touch: a new root `conftest.py`, `tests/`,
`pyproject.toml` and `uv.lock` (dev dependencies and type-check paths), and
`README.md` (S3's command). Nothing under `src/`.

### S1. Radicale behind a `caldav_server` fixture

- Radicale is a dev dependency, run as a subprocess of the test run
  (`sys.executable -m radicale`) on a free port on 127.0.0.1, with its config,
  users and data in a pytest temp directory. `uv sync` already installs it in
  CI, so `test.yml` needs no service container and doesn't change.
- `tests/support/` holds the fixture, registered from a root `conftest.py`, so
  that `phase_tests/` can use it later without changes here.
- `caldav_server` yields a frozen dataclass `CalDavAccount` with `url`,
  `username` and `password` (password kept out of its `repr`). `url` is what
  goes in `[caldav] url`: a place to start discovery, not the calendar home.
- One server process per test session, and a new account for each test that
  asks for the fixture.
- Setup failures raise something other than `AssertionError`, because the phase
  test treats an `AssertionError` as calcify's fault (phase plan, section 2).

Acceptance criteria:

1. Starting from `url` alone, with the account's credentials, a test finds the
   calendar home by `current-user-principal` then `calendar-home-set`, and
   finds no calendars there.
2. Over plain HTTP, a test makes a VTODO-only list, stores a task under a file
   name that differs from its UID, and reads it back with an
   `X-CALCIFY-TEMPLATE` value intact and an ETag.
3. A `sync-collection` report with the token from before one edit and one
   delete names exactly those two objects.
4. No credentials, or a wrong password, gives 401.
5. Two accounts made in one session differ, and a list made in one is not
   found in the other.
6. If the server process exits before it answers, setup raises an error that is
   not an `AssertionError` and includes the server's output. A test starts it
   with a broken config to show this.
7. Stopping the server ends its process: a test starts one, stops it, and sees
   the process has exited and the port refuses connections.
8. `uv run basedpyright` covers the root `conftest.py`, and every end gate
   passes with no change to `.github/workflows/`.

### S2. In-memory fake task store

`InMemoryTaskStore` in `tests/support/`, implementing `TaskStore` from
`calcify.model.ports`. E1.4 builds the local copy against it.

- Tests build it from task lists, then act as another client: put a task (new
  or replacing), delete a task by list and UID. Putting a task gives it a new
  ETag, as a server would, and returns the stored task.
- Tests can make it unreachable and reachable again, and make it refuse every
  token issued so far.
- `sync` compares the list now with the list as it was when the token was
  issued. That gives the contract's rules directly, with no change log to keep.

Acceptance criteria:

1. It type-checks where a `TaskStore` is expected, without a cast or ignore.
2. `lists` returns the lists it was built with. `load` returns every task in
   the list, completed and cancelled ones too, and nothing from other lists.
3. `sync` with the latest token and no changes returns a `DeltaSync` with
   nothing in it, and a token that works for the next `sync`.
4. After one add, one edit and one delete, `sync` returns a `DeltaSync` with
   the first two in `upserted`, carrying their new ETags, and the third's UID
   in `removed`. Repeating `sync` with the same old token gives the same
   changes.
5. A task edited twice between syncs appears once, as last written. A task
   added and deleted between syncs appears in neither field. A task deleted and
   put back appears only in `upserted`.
6. `sync` returns a `FullSync` for a token from another instance, a token
   issued for another list, a made-up token, and a token it was told to refuse.
   The token in that `FullSync` works.
7. While unreachable, `lists`, `load` and `sync` raise `StoreError`. Once
   reachable, `sync` with a token from before the outage returns the changes
   made during it.
8. An unknown list id raises `StoreError` from `load` and `sync`.

### S3. Run the CalDAV-backed tests against Stalwart

- A pytest option, `--caldav-server=radicale|stalwart`, default `radicale`.
  With `stalwart`, the same `caldav_server` fixture gives an account on a
  Stalwart container. Tests don't know which server they have.
- Stalwart runs in Docker from images pinned by version, published on a free
  port on 127.0.0.1 only. It holds only test data and is removed afterwards.
- It is set up by script, with no web page to click through. Section 2 has the
  steps that were tried.
- The account must have no task lists, as on Radicale. Stalwart gives a new
  account a default calendar that accepts tasks and can't be deleted, so
  default calendars are turned off before any account is made.
- `README.md` documents the gate commands, and that they need Docker:

  ```bash
  uv run pytest --caldav-server=stalwart
  uv run pytest phase_tests --caldav-server=stalwart --runxfail
  ```

  The second works once the phase-test story has added `phase_tests/`; the
  README says so. Pull requests keep to Radicale, so `test.yml` doesn't change.

Acceptance criteria:

1. `uv run pytest --caldav-server=stalwart` passes on a machine with Docker,
   and S1's criteria 1 to 5 are checked there by the same test functions. The
   implementer runs it and puts the result in the PR; CI can't show it.
2. That includes S1's criterion 1: a new Stalwart account has no calendars.
3. After that run, passing or failing, `docker ps -a` and `docker volume ls`
   show nothing left behind by it.
4. Without the option, no Docker command runs: the suite passes with `docker`
   missing from `PATH`.
5. With the option and no working Docker, setup fails with an error that names
   Docker and is not an `AssertionError`. Tests are not skipped, so a gate run
   can't pass without having used Stalwart. A test covers this.
6. An unknown value for the option is a usage error.

## 2. What was checked for this plan

Throwaway runs on this box (aarch64, Python 3.15), on 2026-12-29.

**Radicale 3.9.4**

- Installs and runs on Python 3.15. Discovery from `/`, making a VTODO list, a
  custom property, ETags and sync tokens work.
- A user added to the `htpasswd` file while the server runs can sign in at
  once, so one process can serve an account per test.
- A malformed sync token gets a 403 with `valid-sync-token`.
- Set `[auth] delay = 0`, or failed sign-ins are slowed down on purpose.

**Stalwart 1.2.2** (`ghcr.io/stalwartlabs/stalwart:v1.2.2`, set up with
`ghcr.io/stalwartlabs/cli:1.0.14`; both have arm64 and amd64 images)

1. Start the container with `STALWART_RECOVERY_ADMIN=admin:<password>`, which
   fixes the admin credentials.
2. `update Bootstrap` with a host name and domain, and with
   `requestTlsCertificate` and `generateDkimKeys` false. Restart the container.
3. `update Calendar` with `defaultHrefName` null, then restart. An account made
   after this had no calendars. Whether the second restart is needed wasn't
   checked.
4. `create Account/User` with a name, the domain's id and a password. The user
   name is `<name>@<domain>`.

Plain HTTP on port 8080 serves CalDAV. Use `/dav/cal/` as the account's `url`:
`/` redirects to the web interface. A made-up sync token gets a full listing,
not a refusal, and a sync report also names the list itself. E1.3 should expect
both.

The image declares volumes, so removing the container must remove them too.

## 3. Choices made here

- **Radicale as a subprocess, not a CI service container.** The breakdown says
  "a CI service and a pytest fixture". One fixture gives the same server in CI
  and on a laptop, and the workflow has nothing extra to keep in step.
- **An account per test, not a server per test.** It isolates tests as well,
  and Stalwart is too slow to start for each one.
- **The fake lives in `tests/support/`, not in `src/`.** Only tests use it.
- **No helpers for creating lists and tasks over HTTP.** The phase plan gives
  this fixture a URL, username and password only. The phase-test story adds
  what its seeding needs.
- **Stalwart signs in with an account password.** App passwords are phase 0's
  question (E0.1).
