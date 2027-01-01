# E5.2 Hosting the web app: epic plan

Epic: `calcify-dtz.2` (lane Server). Date: 2027-01-01.

This epic makes the server ready to host the web client: the front end at `/`, a
plain page for a failed sign-in, a config setting that names the lists to
manage, and two facts the client needs (the timezone, and who is the admin).
Numbers in brackets are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
and the [phase plan](README.md), whose 1.1 to 1.3 and 1.8 are the contract. It is
planned against `main` at `b1f8bd3`, which has the contract and the failing phase
test. Every API route is under `/api` already (E5.1).

## 1. Stories

Each is stacked on the one before.

| Key | Story | Track |
| --- | --- | --- |
| S1 | Serve the front end at `/` | full |
| S2 | Send a failed sign-in to a plain page | full |
| S3 | Send the household's timezone, and say who is the admin | full |
| S4 | Name the lists to manage in the config | full |

All are on the full track, because Dan asked for only the full loop in this
phase. S3 makes `test_hosting` pass and removes its marker. S4 is last because
the phase test does not cover it. S2 closes `calcify-g9w`.

**Files.** Anything else a story needs is a finding for triage.

- S1: `src/calcify/frontend.py` (new), `src/calcify/web/index.html` (new),
  `src/calcify/app.py`, `tests/test_frontend.py` (new),
  `tests/test_api_session.py`, `README.md`.
- S2: `src/calcify/api/auth.py`, `src/calcify/web/sign-in-failed.html` (new),
  `tests/test_api_sign_in.py`, `tests/test_frontend.py`, `README.md`.
- S3: `src/calcify/api/schemas.py`, `wire.py`, `events.py`, `auth.py`,
  `members.py` and `context.py` in the same folder, `tests/test_api_wire.py`,
  `tests/test_api_events.py`, `tests/test_api_session.py`,
  `tests/test_api_members.py`, `tests/test_api_shapes.py`,
  `tests/test_startup.py`, `phase_tests/test_phase_1.py`, the marker of
  `test_hosting` in `phase_tests/test_phase_5.py`, `README.md`.
- S4: `src/calcify/model/config.py`, `src/calcify/config.py`,
  `src/calcify/store/store.py`, `tests/test_config.py`, `tests/test_model.py`,
  `tests/store/test_lists.py`, `tests/state/test_lists_caldav.py`,
  `tests/test_startup.py`, `tests/support/account.py`,
  `tests/support/calcify_process.py`, `README.md`.

**Beside this epic.** E5.3 (Domain) also edits `api/schemas.py`, `api/wire.py`,
`app.py`, the README's Status paragraph and another marker in
`test_phase_5.py`. Whoever merges second keeps both changes. This epic leaves the
routes of tasks and templates alone. The web client's own project is in `web/` at
the top of the repo, and this epic does not touch it.

## 2. How it is built

### 2.1 The front end (S1)

`calcify.frontend` has one function, which `calcify.app` calls after it has
included the API's router:

```python
def serve_front_end(app: FastAPI, directory: Path): ...
```

It takes the folder, so a test can give it one with more files in it. The app
gives it `src/calcify/web/`, found from the package's own location.

The files come from Starlette's `StaticFiles`, which refuses paths that leave
the folder. A `GET` or `HEAD` that finds no file gives `index.html` with 200
instead. It has to run only when **no** route of the API matches, also not in
part, so it replaces the router's default handler (`app.router.default`). The
handler passes `/api`, `/auth` and everything below them on to the default
handler that was there, which answers 404 with JSON.

Two simpler ways were tried for this plan and do not work:

- **FastAPI's own `app.frontend('/', ..., fallback='index.html')`** gives the
  index page only to a request whose `Accept` names `text/html`, and to those
  also under `/api`. So `GET /api/no-such-call` in a browser would be the index
  page, and `GET /chores/some-id` from the phase test would be 404.
- **A mount or a catch-all route at `/`** also matches a path of the API called
  with the wrong method. `GET /api/templates`, which is 405 today, would be the
  index page, and `/api/me/` would no longer be redirected.

| Request | Answer |
| --- | --- |
| `GET` or `HEAD` of `/`, or of a path with no file | The index page, 200 |
| `GET` or `HEAD` of a file in the folder | The file, with its own content type |
| A folder inside it, a path with a null byte or one that is too long | The index page, 200 |
| A path that leads out of the folder | The index page, 200. Never the file |
| Another method outside `/api` and `/auth` | 405 with JSON |
| An unknown path under `/api` or `/auth`, or those two themselves | 404 with JSON, whatever the method or the `Accept` |
| A known path under them with the wrong method | 405 with JSON, as now |

`/apiary` is not under `/api`, so it gives the index page. Nothing here needs a
session, and nothing here reads `Context`.

`index.html` is a small page that says that calcify is running and that the web
client is not built yet. Neither page loads anything from elsewhere. The build
backend puts every file in the package into the wheel, so no packaging setting is
needed (checked for this plan).

### 2.2 A failed sign-in (S2)

Every failure of `/auth/login` and of the callback is a 302 to
`/sign-in-failed.html`, with no query, so nothing about the cause reaches the
browser. The cause is logged as now. This replaces the 400, 500 and 502 that
phase 1 decided on
([record](../../decisions/phase-1/calcify-num.6.md)).

What the cookies do stays as it is: a callback with an unusable sign-in cookie or
another `state` leaves the sign-in cookie, and every other one clears it.

The page says that signing in failed and links to `/auth/login`. It has no
script and does not go there by itself, so a provider that is down can't cause a
loop.

### 2.3 Timezone and admin (S3)

- `Snapshot` gains `timezone: str`, the config's IANA name. `snapshot_event`
  takes the `ZoneInfo` as an argument, and the stream passes
  `Context.timezone`.
- `GET /api/me` answers with a new shape `Me`: `id`, `name` and `admin`. `Member`
  does not change, so the snapshot's members, the member events and the member
  routes do not say who is the admin.
- One function decides who the admin is, for both `/api/me` and the 403 of the
  member routes, so that they can't disagree. With no admin in the config,
  nobody is.

### 2.4 Lists to manage (S4)

**Config.** `only_lists` is a list of list ids in `[caldav]`. Left out, it is the
empty tuple in `CalDavConfig.only_lists`, which means all but `exclude_lists`.

- An empty list in the file is refused.
- A file with both keys is refused, also if `exclude_lists` is empty. The
  message names both keys and no value.

**Store.** `CalDavStore.lists` is the only place that picks lists, and everything
else follows from it: the copy, the stream, and the 404 for a write to another
list. With `only_lists`, it gives the calendars that hold tasks and are named.

- A name that fits none of those is warned about once, and again after it was
  there and went away, as for `exclude_lists`. The list is picked up by the next
  sync once it exists.
- **A named calendar that holds only events is warned about too.** For
  `exclude_lists` it isn't, because leaving it out is what was asked. Here the
  household named a list that it will never see.
- If no named list exists, calcify starts with no lists and waits.

## 3. The stories

### S1. Serve the front end at `/`

1. Each row of the table in 2.1 holds, against a folder that has an `index.html`,
   a second page and a script in a subfolder. The paths of the third and fourth
   row include `/%2e%2e/<file>` and `/..%2f<file>` for a file that exists beside
   the folder. Its text is in no answer.
2. Rows one and six hold both with `Accept: */*` and with `Accept: text/html`.
   For row six the paths include `/api`, `/api/`, `/api/no-such-call`, `/auth`
   and `/auth/no-such-call`, and the methods `GET` and `POST`.
3. `GET /api/templates` and `GET /auth/logout` are 405 with `Allow: POST`, and
   `GET /api/me/` still redirects to `/api/me`.
4. `/apiary` and `/authors` give the index page.
5. The app itself, with no context attached and no session cookie, gives
   `src/calcify/web/index.html` at `/`, at `/chores/some-id`, and at the four old
   addresses of FastAPI's pages (`/openapi.json`, `/docs`,
   `/docs/oauth2-redirect`, `/redoc`). `/api/docs` and `/api/openapi.json` still
   work.
6. Every path of `API_ROUTES` in `tests/test_api_session.py`, called without its
   `/api` prefix, never reaches the API: a `GET` gives the index page and any
   other method is 405.
7. The app has no route outside `/api` and `/auth`, and the schema has no
   operation there. The greeting `Hello, world` is gone, from the README too.
8. `uv build --wheel` gives a wheel that holds `calcify/web/index.html`. The
   implementer checks this once and reports it. It is not a test, because a build
   may need the network.

### S2. Send a failed sign-in to a plain page

1. Each case of `REFUSALS` in `tests/test_api_sign_in.py` is a 302 whose
   `Location` is exactly `/sign-in-failed.html`. No session cookie is set, no
   member or session is stored, the step is logged, and no secret is in the
   answer or the log, as now.
2. A provider that can't be used at `/auth/login` gives the same 302, for each of
   the three causes tested today. It sets no cookie, the step is logged, and the
   next try works once the provider answers.
3. A database fault in the callback gives the same 302. It sets no session
   cookie, clears the sign-in cookie, and is logged at the database step.
4. The sign-in cookie is left and cleared as before: a stray callback in the
   middle of a sign-in leaves it, and the sign-in can then still be finished
   once. The second use of the same callback is the 302 to the failed page.
5. A failed callback in a browser that has a live session leaves that session
   working, and its cookie untouched.
6. `GET /sign-in-failed.html` from the app, without a session, is 200, HTML and
   not the index page. It has a link to `/auth/login`, no script and no
   automatic redirect.
7. A sign-in that works still ends at `/`, and the routes that need a session
   still answer 401 with JSON, not a redirect.

### S3. Send the household's timezone, and say who is the admin

1. The snapshot has `timezone`, also when it is otherwise empty. A stream of an
   app whose context has `Europe/Paris` starts with `"timezone":
   "Europe/Paris"`.
2. A running calcify whose config says `Europe/Paris` sends that in its snapshot,
   so the value comes from the config file.
3. `GET /api/me` is exactly `id`, `name` and `admin`: true for the member the
   context names as the admin, false for another, and false for everyone when it
   names nobody. Without a session it is 401.
4. After the admin renames a member, that member's `/api/me` has the new name and
   still `admin` false.
5. The snapshot's members, `member.upserted`, `member.removed`, `GET
   /api/members` and the answer to a rename have exactly `id` and `name`.
6. The OpenAPI schema gives `Me` for `GET /api/me`, with all three fields
   required. `timezone` is a required field of the `Snapshot` model's own JSON
   schema: the event stream's shapes are not in the OpenAPI schema.
7. Phase test 1 expects `timezone` in both snapshots and `admin` false in
   `/api/me`. The member in its snapshots is `id` and `name` only. Nothing else
   in its steps changes.
8. The `xfail` marker of `test_hosting` is removed and the test passes. The other
   four keep theirs. The implementer runs `test_hosting` and `test_phase_1` by
   name, and the rest is left to CI.

### S4. Name the lists to manage in the config

1. A file with `only_lists = ["chores", "errands"]` and no `exclude_lists` loads
   with those two. Without `only_lists`, it is the empty tuple and
   `exclude_lists` works as before.
2. `only_lists = []`, a string and a list with a number are refused, and the
   message names `caldav.only_lists`.
3. A file with both keys is refused, also when `exclude_lists` is `[]`. The
   message names both keys. The password and the client secret are not in the
   traceback.
4. Against the CalDAV server with `chores`, `errands` and a calendar of events,
   `only_lists` of `chores` gives `chores` alone. A name whose URL segment is
   percent-encoded is matched by its decoded id.
5. A name that is not on the account, and one that is a calendar of events only,
   are each warned about once over three lookups. The other named list is still
   given. The warning names `only_lists` and the id.
6. A missing name is warned about again after the list was there and was deleted,
   and a lookup that fails in between does not make it warn again. The tests of
   `exclude_lists` pass unchanged.
7. Through the local copy, with `only_lists` of `chores` and `garden`, and only
   `chores` on the account at the start:
   - A list `pantry` made by another client is not published, and writing to it
     is `NotFound`.
   - `garden`, made later, is published by the next sync with its task, and can
     be written to.
8. With only missing names, the copy loads with no lists, and the named list is
   published once it is made.
9. A running calcify whose config has `only_lists = ["chores"]`, on an account
   that also has `errands` with a task, sends a snapshot with the list `chores`
   and its tasks only.
10. The README describes both ways to choose lists [3.2] and says that giving
    both is an error.

## 4. Left out

- **How long a browser keeps the front end's files.** The pages are sent with an
  `ETag` and no `Cache-Control`, so a browser may keep an old index page for a
  while after an upgrade. That starts to matter with the web client's build,
  whose scripts change their names, and belongs to the work that puts the build
  in `src/calcify/web/`.
- **A missing script gives the index page**, as the phase plan says (1.8), and
  not a 404.
- **Putting the web client's build in `src/calcify/web/`.** The web project
  builds into `web/dist` for now. Whoever joins the two must keep
  `sign-in-failed.html`.
- **`ListId`'s docstring** in `calcify.model.tasks` names only `exclude_lists`.
  It is still true, and the file is the Domain lane's.

## 5. Choices this plan makes

None changes the design or the phase plan.

- **Another method outside `/api` and `/auth` is 405.** The phase plan only
  speaks of `GET`. 405 is what the file server gives, and a stray `POST` should
  not look as if it worked.
- **Both list settings in one file are refused even if `exclude_lists` is
  empty.** "Giving both" is read as the key being there. The message says what to
  remove.
- **Naming a calendar of events in `only_lists` is logged** (2.4).
