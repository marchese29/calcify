# calcify

A chore tracker and reminder app that keeps all of its data in CalDAV. Chores are
stored as ordinary CalDAV tasks (VTODO), so any reminders client still works on
them, including Apple Reminders and Siri on an iPhone. calcify adds the features
those clients don't have.

Status: scaffold. Every API route from the design doc, and the member routes,
exists with typed request and response bodies, under `/api`; the sign-in routes
are under `/auth`. All but `GET /auth/login` and the OIDC callback need a
session. Sign-in through OpenID Connect, `GET /api/me`, `POST /auth/logout`, the
`GET /api/events` stream, the member routes, `POST /api/lists/{list}/tasks`,
`PATCH` and `DELETE /api/lists/{list}/tasks/{uid}`, `POST .../complete`,
`POST .../reopen` and `POST .../postpone` on a task, `POST /api/templates`, `PATCH` and
`DELETE /api/templates/{id}`, starting a template with
`POST /api/templates/{id}/instances`, skipping a task and reading its history,
`GET /api/tasks/finished`, which lists the tasks completed or skipped since a
given time, `POST /api/schedules/preview`, which shows the next dates a schedule
would give, and `GET /api/status`, which says how syncing is going, are
implemented. A task can
be started, blocked and unblocked with `PATCH`. A skip can be taken back, which
removes the next instance unless somebody changed it or calcify was restarted
since. The stream's snapshot gives the household's timezone, and `GET /api/me`
says whether the member is the admin.
Every other path serves the front end, the [web client](#web-client). At
startup calcify loads the task lists it manages before it listens, then polls the CalDAV
server for changes. Completing an instance, in calcify or in another client, runs its
template's actions. A chore can be due on its date, some days later or never.
A chore on a calendar pattern that has no first date gets one when it is first
made. A chore's instances take turns by its rule, however they
are made: on completion, on a skip or by starting it. A chore can be done once
without starting it again, with `one_time` on the start call: that instance uses
up no turn, and completing or skipping it runs no actions. Un-completing an
instance removes the follow-ups nobody has changed, except those made before the
last restart. Each edit of a template says whether it changes the open
instances too, with `change_open_instances`; if it does, what the edit changed
is rewritten on them.
The server shows the schema at `/api/docs`.

## Configure

Calcify reads the TOML file named by the `CALCIFY_CONFIG` environment variable.
Every key without a default is required, and an unknown key is an error.

```toml
database = "/var/lib/calcify/calcify.db"  # its directory must exist
public_url = "http://localhost:8000"      # the redirect URI is this + /auth/oidc/callback
timezone = "America/Los_Angeles"          # the household's; also for times other clients write without a zone
admin = "dana"                            # the admin's member id; default none

[caldav]
url = "https://dav.example/"
username = "household"
password = "..."
# only_lists = ["chores"]                 # manage only these lists; default all
# exclude_lists = ["work"]                # manage all but these lists; default none
poll_interval_seconds = 300               # default 45, or 300 with jmap_url
jmap_url = "https://dav.example/.well-known/jmap"  # optional; default none

[oidc]
issuer = "https://id.example"
client_id = "calcify"
client_secret = "..."
```

`public_url` must match the address you use to reach calcify.

Choose which task lists calcify manages in one of two ways. A list is named by
its id, the last part of its URL, and giving both keys is an error.

- `only_lists` names the lists to manage. A list made later in another client
  stays out until it is named. A name with no task list on the account is logged,
  and the list is picked up once it exists. An empty list is an error.
- `exclude_lists` names the lists to leave alone. calcify manages every other
  list that can hold tasks, also ones made later. With neither key, it manages
  all of them.

For tests only, a `[testing]` table pins the server's day, so that due dates stay
where a test put them. The clock starts at noon of that day, in `timezone`, and
runs on; sessions keep the real clock. It is refused unless `public_url` is on
this machine (`localhost` or a loopback address) or on a private network
(`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16` or `fc00::/7`), so that another
device at home can open a test server. Every other address is refused,
link-local ones and `0.0.0.0` included, and so is every other host name.

```toml
[testing]
today = 2027-01-12
```

The server with sample data for browser tests, `npm run serve:browser` in `web/`,
takes two variables for opening it from a phone or another device.
`CALCIFY_BROWSER_HOST` (default `127.0.0.1`) is the IPv4 address it and its test
identity provider listen on and are reached at; set it to this machine's address
on the home network. `CALCIFY_BROWSER_TODAY`, a date such as `2027-01-12`,
replaces the pinned day of `web/browser-tests/today.json`; set it to the real
day, which is what a phone counts from.

A sign-in that fails ends at `/sign-in-failed.html`, and the log names the step
that failed.

`jmap_url` is optional, and setting it turns push on: calcify holds the server's
JMAP event stream open and syncs as soon as a change is announced. It is the URL
of the JMAP session resource, usually `https://<host>/.well-known/jmap`. calcify
signs in there with the CalDAV user name and password, and sends them only to
that URL's own scheme, host and port.

With push, polling is a safety net, so `poll_interval_seconds` defaults to 300
rather than 45. After a failure, and while no event stream has proved healthy,
calcify polls every 45 seconds, or every `poll_interval_seconds` if that is
shorter. A change to a list that another account owns and shares with calcify's
account is not announced and waits for the poll, so a household with such lists
should keep the poll short.

## Web client

The web client in `web/` is not in git in its built form, so build it before you
run calcify. With the Node version in `web/.nvmrc`, from the root of the
checkout:

```bash
(cd web && npm ci && npm run build)
```

The build goes into the server's package, in `src/calcify/web/`. `uv run calcify`
then serves it at `/`, and a wheel made with `uv build` holds it. Run the command
again after the client's code changes. Without a build, `/` is a page that says
the client is not built.

## Develop

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync                                                # install deps into .venv
export CALCIFY_CONFIG=/path/to/calcify.toml            # needed by both servers below
uv run uvicorn calcify.app:app --reload                # dev server with reload, :8000
uv run calcify                                         # plain server, :8000
curl localhost:8000/                                   # the front end's page
uv run pytest                                          # tests
uv run pytest phase_tests                              # phase tests
uv run ruff check && uv run ruff format --check        # lint
uv run basedpyright                                    # type check
```

## Phase gate

Tests use a Radicale server, on pull requests too. At a phase gate they also run
against Stalwart. Both commands need Docker:

```bash
uv run pytest --caldav-server=stalwart
uv run pytest phase_tests --caldav-server=stalwart
```
