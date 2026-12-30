# E1.6 OIDC sign-in: epic plan

Epic: `calcify-num.6`. Lane: Server. Date: 2026-12-29.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
and the [phase plan](README.md). It delivers sign-in through the household's
identity provider, members and sessions in SQLite, and a session check on every
route that needs one. Numbers in brackets are design sections.

## 1. Stories

They land in this order, each stacked on the last.

| Key | Story | Track |
| --- | --- | --- |
| S1 | Run the test identity provider in its own environment | Light |
| S2 | SQLite database with members and sessions | Full |
| S3 | Session check on every route, `GET /me` and logout | Full |
| S4 | Sign-in through OpenID Connect | Full |

Files this epic may touch: `src/calcify/db/` (new), `src/calcify/api/`,
`tests/`, `pyproject.toml`, `uv.lock` and `README.md`. Not `calcify.model`,
`calcify.app`, `phase_tests/` or `.github/`.

S1 edits `tests/support/identity_provider.py`, which the Ops lane wrote. The
[phase decisions](../../decisions/phase-1/calcify-num.md) require its result
before Authlib becomes a runtime dependency, so it is done here.

**The phase test keeps failing as expected.** `calcify.app` loads no config
until E1.8, so after this epic the phase test gets past step 1 and stops at
`GET /auth/login`, which answers 500. That is still an `AssertionError`, so the
`xfail` marker stays.

### S1. Run the test identity provider in its own environment

`oidc-provider-mock` 0.4.8 needs Authlib below 1.10, and the constraint for it
would hold calcify's own Authlib back (bead `calcify-3ra`, which this story
settles).

- The provider becomes a small script in `tests/support/` with inline
  dependencies (`oidc-provider-mock==0.4.8`, `authlib<1.10`) and its own lock
  file from `uv lock --script`. The fixture runs that script.
- The environment is prepared before the fixture's startup timeout begins, so a
  first download isn't mistaken for a provider that won't start.
- `oidc-provider-mock` and `constraint-dependencies` leave `pyproject.toml`.

Acceptance criteria:

1. `pyproject.toml` has no Authlib constraint, and `uv.lock` contains neither
   `oidc-provider-mock` nor a constraint on Authlib.
2. The script's lock file is committed, and the fixture runs with `--locked` or
   its equivalent, so a stale lock is an error.
3. Every test in `tests/test_identity_provider.py` passes with its assertions
   unchanged. The `identity_provider` fixture and `IdentityProvider` keep their
   names and fields.
4. If the environment can't be prepared, setup raises `IdentityProviderError`
   with uv's output. A test shows this.
5. A test shows that nothing answers on the provider's port once
   `identity_provider_process` ends.
6. Every end gate passes with no change to `.github/workflows/`.

### S2. SQLite database with members and sessions

A new package, `calcify.db`, built on the standard library's `sqlite3`. It
imports `calcify.model` and nothing else from calcify.

- **Migrations** are an ordered list of SQL steps, with the number applied kept
  in `PRAGMA user_version`. Opening the database applies the missing ones, each
  in one transaction together with its version change.
- **`members`**: `id` (primary key), `sub` (unique), `name`.
- **`sessions`**: a SHA-256 hash of the token (primary key), `member_id`,
  `expires_at`. Removing a member removes its sessions.
- **Operations**: sign in an identity (`sub`, `name` and `preferred_username`,
  the last two possibly missing) and get back a new session token; find the
  member for a token; end a session; list the members (E1.7's snapshot needs
  it).
- The operations are blocking and safe to call from several threads at once.
  The api calls them off the event loop.

Rules:

- A member is created at the first sign-in for a `sub`. Later sign-ins with the
  same `sub` give the same member and change neither its id nor its name.
- The id is made from the part of `preferred_username` before any `@`, or else
  from `name`: accents dropped, lower case, every other run of characters
  turned into one hyphen, no hyphen at either end, at most 40 characters.
  `name` is also used when nothing of `preferred_username` survives this. If
  nothing is left, it is `member`. If it is taken, `-2`, `-3` and so on is
  added.
- The name is `name`, or else `preferred_username`, or else the id. A blank
  claim counts as missing.
- A session lasts 90 days from sign-in and is not extended by use. Signing in
  deletes sessions that have expired.
- A token comes from `secrets` with at least 256 bits, and is new at every
  sign-in. Only its hash is stored.

Acceptance criteria:

1. Opening a path with no file creates the database at the latest version.
   Opening it again changes nothing and keeps its rows.
2. A database at an older version is brought up to date with its rows kept. A
   migration that fails part way leaves the version and the schema as they were
   before it. Tests show both with their own list of migrations.
3. A database with a version newer than the code knows is refused with an error
   that names both versions, and is not changed.
4. Two sign-ins with one `sub` give one member and two different tokens, and
   both tokens find it. The second sign-in carries a different name and
   username, and the member's id and name don't change.
5. Two identities that differ only in `sub` get two members, with ids such as
   `dan` and `dan-2`.
6. A table of claims gives the expected id and name, and every id matches
   `[a-z0-9-]+`. It covers `Dan`, `dan@example.com`, `Zoë Müller`, a name with
   no Latin letters, a blank username, an overlong name, and no claims but
   `sub`.
7. Several threads signing in the same new `sub` at once leave exactly one
   member, and none of them fails.
8. A token stops working 90 days after sign-in, and works just before that. The
   test controls the time without sleeping or patching.
9. After a session is ended its token finds nobody, and the member's other
   session still works. Ending an unknown session is not an error.
10. After a sign-in, the bytes of the database's files don't contain the token.

### S3. Session check on every route, `GET /me` and logout

- What the routes need at run time is one frozen dataclass in `calcify.api`
  with a function that attaches it to a FastAPI app. In this story it holds the
  database and `public_url`. S4 adds sign-in, E1.7 the task feed, and E1.8
  attaches it at startup. Importing `calcify.app` still opens nothing.
- One dependency reads the `calcify_session` cookie and gives the signed-in
  `Member`, or raises 401. The cookie is checked for before the attached object
  is used, so an app with nothing attached still answers 401 without one.
- The check is on by default. It is set where the routers are joined, not on
  each handler, so a route added later is covered without anyone remembering
  it. Only `GET /auth/login` and `GET /auth/oidc/callback` are outside it.
- Setting and clearing the session cookie live together, because a browser
  clears a cookie only when the attributes match. S4 uses the setter.
- `tests/test_api_stubs.py` calls the remaining stubs signed in. `GET /me` and
  `POST /auth/logout` leave it for tests of their own.

Acceptance criteria:

1. A test takes every operation from the app's OpenAPI schema and calls it with
   no cookie. All answer 401, except an explicit list: `GET /`,
   `GET /auth/login` and `GET /auth/oidc/callback`.
2. The same routes answer 401 for a made-up token, an expired session and an
   ended session.
3. A request without a session whose JSON body fails validation gets 401, not
   422.
4. With a session, `GET /me` returns 200 and exactly the member's `id` and
   `name`, and every remaining stub still reaches its handler.
5. `POST /auth/logout` with a session returns 204 and clears the cookie with
   the same path and attributes it was set with. The old cookie then gets 401
   from `GET /me`, and the member's other session still works.
6. The session cookie is `HttpOnly`, `SameSite=Strict` and `Path=/`, with a
   `Max-Age` of 90 days. It is `Secure` when `public_url` is https and not when
   it is http, whatever scheme the request itself came in on.
7. `from calcify.app import app` still works with `CALCIFY_CONFIG` unset, and
   creates no file.

### S4. Sign-in through OpenID Connect

`GET /auth/login` and `GET /auth/oidc/callback`, with Authlib doing the
protocol [6.9]. `authlib>=1.10` and `httpx2`, which Authlib uses for its
requests, become runtime dependencies.

- The authorization code flow, with `state`, `nonce` and PKCE (`S256`). The
  scope is `openid profile`.
- The redirect URI is `public_url`, without any trailing slash, plus
  `/auth/oidc/callback`. It never comes from the request's `Host` header.
- Login puts `state`, `nonce` and the PKCE verifier in one cookie,
  `calcify_sign_in`: `HttpOnly`, `SameSite=Lax`, `Path=/auth/oidc/callback`,
  ten minutes, and `Secure` when `public_url` is https. Starlette's
  `SessionMiddleware` isn't used (section 3).
- The callback compares `state` with the cookie before anything else. A
  callback whose `state` matches uses the cookie up, whether or not sign-in
  then succeeds. One whose `state` doesn't match leaves the cookie alone, so a
  stray request can't break a sign-in in progress.
- Authlib checks the ID token's signature, issuer, audience, expiry and nonce.
  A token answer without an ID token fails the sign-in.
- `name` and `preferred_username` are each chosen on their own: userinfo's
  value when it is there and not blank, otherwise the ID token's. Providers
  differ in which of the two carries profile claims, and S2 never corrects an
  id or name once it is made. A value that isn't a string counts as missing.
- Userinfo is fetched whenever the provider advertises the endpoint. If that
  request fails, or its answer has another `sub` or none, the sign-in fails
  rather than going on with the ID token alone, because a half-read identity
  would be permanent.
- Everything the provider can get wrong in the callback is 400, as the phase
  plan says, including a provider that can't be reached or whose answer isn't
  what the protocol promises. Authlib raises many unrelated exception types for
  such answers (section 2), so one function holds the whole exchange with the
  provider and turns any `Exception` from it into calcify's own sign-in error.
  The database is written outside that function, so a fault there is still 500.
- The step that failed, the exception's type and an `OAuthError`'s `error` code
  are logged. The provider's own text is neither logged nor repeated in the
  answer, since it can echo the request. No record that calcify writes, and no
  answer, holds a code, a token, the client secret or the value of either
  cookie. Uvicorn's access log is outside this rule (section 4).
- `GET /auth/login` contacts the provider only when it is called, so calcify
  can start while the provider is down. If discovery fails or its answer is
  unusable, login is 502 and the next attempt tries again. An unusable answer
  is never kept. Authlib does keep one (section 2); making a new client for
  each request avoids that, at the cost of one small extra request.

Acceptance criteria:

1. A full sign-in through the `identity_provider` fixture ends with a 302 to
   `/` and the session cookie from S3. `GET /me` then returns the provider's
   name, and an id that matches `[a-z0-9-]+`.
2. The redirect from `GET /auth/login` goes to the provider's authorization
   endpoint with `response_type=code`, the configured client id, the redirect
   URI built from `public_url`, a `state`, a `nonce` and an `S256` challenge.
   The redirect URI is the same when the request's `Host` header differs. Two
   logins give different `state` and `nonce` values.
3. The `calcify_sign_in` cookie has the attributes above, with `Secure`
   following `public_url`. A successful callback clears it.
4. Each of these gives 400, no session cookie and no new row in `members` or
   `sessions`: no `state`, a wrong `state`, no `calcify_sign_in` cookie, an
   unreadable one, no `code`, a made-up `code`, the provider's `access_denied`
   answer, an ID token with another nonce, a provider that can't be reached at
   the callback, a token answer that is HTML with status 200, a token answer
   with no `id_token`, a key set that is `{}`, and a userinfo answer that is
   HTML with status 200.
5. After a callback with a wrong `state`, the original callback still succeeds.
   Repeating a successful callback gives 400.
6. Signing in twice as one user gives one member. A second user (another `sub`)
   gets a second member.
7. A userinfo answer whose `sub` differs from the ID token's, or is missing, is
   refused with 400 and no new rows. The member gets the right name and id in
   each of these: the ID token has only `sub` and userinfo has the claims;
   userinfo has only `sub` and the ID token has the claims; userinfo's `name`
   is blank and the ID token's isn't; both have a name, and userinfo's is used;
   the provider advertises no userinfo endpoint.
8. `GET /auth/login` answers 502 with no provider listening, when discovery
   answers HTML with status 200, and when the discovery document has the right
   issuer but no `authorization_endpoint`. After each, once the provider answers
   properly, the same app signs in without a restart.
9. A full sign-in works with a trailing slash on the issuer in the config, and
   with one on `public_url`. In the second case the redirect URI sent to the
   provider has no `//` in its path.
10. In the cases of criterion 4 and the refused ones in criterion 7, no record
    from calcify's own loggers, at any level and with its traceback included,
    contains the client secret, the code, an access or ID token, or either
    cookie's value, and neither does the answer. One case has the provider
    repeat the code in `error_description`. Each case does log a record that
    names the step that failed.
11. `auth` has no stubs left, `tests/test_api_stubs.py` has no auth cases, and
    `README.md`'s status says sign-in works but isn't started by
    `calcify.app` until E1.8.

## 2. What was checked for this plan

Throwaway runs on this box (aarch64, Python 3.15), on 2026-12-29.

- `oidc-provider-mock` 0.4.8 is still the newest version, so the constraint
  can't simply be removed.
- The provider runs from a script with inline dependencies and its own lock
  file. Under `uv run --script`, a terminate signal reaches the provider and it
  shuts down.
- Authlib 1.10.0 as the client signs in to that provider with PKCE and a nonce.
  It uses `httpx2` and warns when it falls back to `httpx`. It ships type
  information, which 1.9 does not.
- `StarletteOAuth2App` has `create_authorization_url`, `fetch_access_token`,
  `parse_id_token` and `userinfo`, which work without a Starlette session.
  `OAuth().register(...)` is typed as possibly `Any`, so give its result a
  declared type once.
- **Authlib's failures have no common base class.** A wrong nonce raises
  `InvalidIDTokenError` and a bad code its base class, `OAuthError`. An
  unreachable provider and an error status raise kinds of `httpx2.HTTPError`.
  Malformed answers with status 200, tried against a small stub server, raise
  neither:

  | Answer | Result |
  | --- | --- |
  | Discovery, key set or userinfo is HTML | `json.JSONDecodeError` |
  | Discovery is a JSON list | `AttributeError` |
  | Discovery has no `authorization_endpoint` | `RuntimeError` |
  | Token answer is HTML or a JSON list | `ValueError` |
  | Token answer has no `id_token` | No error; `parse_id_token` returns `None` |
  | Key set is `{}` | `KeyError` |
  | Key set is a list, or `id_token` isn't a string | `TypeError` |

- **Authlib keeps what it fetched.** A discovery document with the right issuer
  and no endpoints stays in the client after the provider is mended, so every
  later sign-in through that client fails. By its source, a key set of
  `{"keys": []}` is kept too.
- **`userinfo` compares `sub` only when told what to expect.** The token passed
  to it must have the ID token's claims under the key `userinfo`. Without them
  an answer for another `sub` is accepted silently.
- The provider lets a test change the nonce in the authorization URL, choose
  `action=deny`, sign in any `sub`, and set a user's claims with
  `PUT /users/<sub>`. It can't produce the malformed answers in S4's criteria 4
  and 8, or criterion 7, so S4 adds a small stub provider to `tests/support/`
  whose answers a test chooses.
- In FastAPI 0.165, a dependency's 401 comes before body validation, but a body
  that isn't JSON at all gets 422 first.

## 3. Choices made here

- **Plain `sqlite3` and SQL migrations, not SQLAlchemy and Alembic.** There are
  two tables now and one more in phase 2.
- **No `SessionMiddleware`.** It needs a signing key, which the config file
  doesn't have, and it has to be added when the app is created, before the
  config is read. Signing would add nothing: the cookie only has to come from
  the browser that started the sign-in, and `state` proves that.
- **One sign-in at a time per browser.** Starting a second replaces the first,
  whose callback then gets 400. Trying again fixes it.
- **Sessions last 90 days.** The design gives no lifetime. This keeps household
  members from signing in often and still ends forgotten sessions.
- **The name isn't refreshed at later sign-ins.** Phase 2 lets the admin rename
  members, and a refresh would undo that.
- **A body that isn't JSON gets 422 without a session.** FastAPI parses it
  before any dependency runs. The request reaches no handler and the answer
  tells nothing about the household, so the phase plan's 401 rule is read as
  covering requests that FastAPI can parse.

## 4. For later epics

- **`GET /` must never need a session.** The browser doesn't send a `Strict`
  cookie on the redirect that ends sign-in, because the navigation began on the
  provider's site. Requests made by the loaded page do send it.
- **E1.7** decides what happens to an open stream when its session ends. The
  check here runs when a request starts.
- **E1.8** opens the database, builds the object from S3 and attaches it at
  startup.
- **E1.8** also decides about uvicorn's access log. Under the start command in
  phase plan 1.4 it prints each request's query string, so every callback logs
  its `code` and `state`. Until then that is accepted: the code works once, is
  normally used up by the time the line is written, and can't be redeemed
  without the PKCE verifier and the client secret, which are not in that log.
- **E2.3** removes members. An id must not be given to a new member while tasks
  may still name the old one, and S2's rule only avoids ids now in the table.

## 5. Refute findings and how each was handled

All four were accepted, all in S4. None changes the design.

| Finding | Handled |
| --- | --- |
| Taking the name only from userinfo can permanently mint the wrong member | Each claim is chosen on its own, userinfo first and then the ID token. Criterion 7 has the mirror case, a blank value, and a provider with no userinfo endpoint. A failed userinfo request fails the sign-in, for the same reason. The story's description carries the new rule |
| A malformed provider answer raises errors outside the two families listed | Confirmed by running it, which found `AttributeError`, `KeyError` and `TypeError` too. Section 2 lists them, and S4 turns any exception from the exchange into one sign-in error instead of naming families. Criteria 4 and 8 cover the malformed answers. The same run showed that Authlib keeps an unusable document, so S4 forbids that and criterion 8 tests it |
| "The log never holds a code" is false under the pinned start command | The rule now covers the records calcify writes. Section 4 accepts uvicorn's access log for now, says why, and leaves the decision to E1.8. Criterion 10 names tokens and covers cases that fail after tokens were issued |
| A trailing slash in `public_url` breaks sign-in | It is stripped when the redirect URI is built, and criterion 9 covers both settings |
