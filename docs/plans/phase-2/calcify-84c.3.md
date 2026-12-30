# E2.3 Members: epic plan

Epic: `calcify-84c.3` (lane Server). Date: 2026-12-29.

This epic lets the admin list, rename and remove members, sends `member.*`
events on the stream, and maps list changes to `list.*` events. It also adds
the member routes to the API tables in design section 7, as Dan decided on the
epic. There is no deactivate. Numbers in brackets are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
and the [phase plan](README.md), and follows the phase plan's 1.3, 1.4 and the
E2.3 notes in its section 3. It is planned against `origin/main` at `a6c7fe8`,
which has the contract story, the harness (H1 and H2) and E2.4. The one file in
`docs/decisions/phase-2/`, `harness.md`, is about the direct CalDAV helpers and
binds nothing here.

**Base.** S1's branch is cut from `origin/main` at `a6c7fe8` or later. When
this plan was written the local `main` of the main checkout was at `525d231`,
ten commits behind, without H1 and H2 (the fake's `remove`, `DANA` and `SAM` in
`tests/support/identity_provider.py`, and `harness.md`). The run fast-forwards
local `main` before it cuts S1's worktree; the fast-forward is clean.

Section 9 says how each finding of the two refute rounds was handled.

## 1. Stories

They land in this order, each stacked on the last.

| Key | Story | Track | Stacked on |
| --- | --- | --- | --- |
| S1 | Send `list.upserted` and `list.removed` for list changes | light | main |
| S2 | Rename, remove and return of members in the database | full | S1 |
| S3 | Send `member.upserted` and `member.removed` on the stream | full | S2 |
| S4 | Admin routes to list, rename and remove members | full | S3 |

S1 is light: the mapping is three rows of a table the phase plan already fixes
(1.3, Events), in a pure function. S2 to S4 are full: S2 decides what removal
does to an id and to sessions, S3 decides how the snapshot and the events stay
in step, and S4 is the one place the admin check is written.

**Files this epic may touch.** The Server lane owns `api`, `db` and `app`.

- `src/calcify/api/`, `src/calcify/db/`, and the one line of
  `src/calcify/app.py` that builds the `Context` (S3 passes it the member
  changes; S4 passes it `config.admin`).
- `tests/db/`, `tests/test_api_*.py`, a new `tests/test_api_members.py`,
  `tests/test_startup.py`, and `tests/support/api.py`, the route-test helper
  this lane wrote in phase 1.
- `tests/conftest.py`, in S3 only, and only the line of the `attached` fixture
  that builds the `Context`. That fixture is this lane's own: the Server
  lane's phase 1 stories wrote it for the route tests.
- `docs/design/2026-11-21-caldav-storage.md`, section 7.3 only (S4).

Not `calcify.model`, `calcify.state`, `calcify.store`, `calcify.config`,
`phase_tests/`, the rest of `tests/conftest.py`, or anything else under
`tests/support/`. `Context` is built in two places, `calcify.app` and the
`attached` fixture, and every other test derives its context from the fixture
with `replace`, so the other lanes' tests need no change. If a story finds it
needs a file outside this list, that is a finding for triage, not a quiet
edit.

**The phase test keeps failing as expected.** After S3, step 1's wait for
`member.upserted` is met and the test stops at step 3, where `POST
/lists/home/tasks` is still a stub. The `xfail` marker stays; E2.2 removes it.

## 2. What the breakdown lists, and where each part lives

| Breakdown or phase plan line | Where it is done |
| --- | --- |
| Admin routes to list, rename and remove members | S4, on the database methods from S2 |
| `member.*` events | S3 for the mechanism and sign-in; S4 for rename and remove |
| No create route; a member comes into being by signing in [6.9] | Already so. S3 makes a first sign-in send `member.upserted` |
| A removed member's row is kept, with a migration; the id is retired | S2 |
| E2.3 owns the mapping of list changes to `list.*` | S1 |
| The routes are added to design section 7 | S4, in the same pull request as the routes |
| The `admin` config key and its validation | Already merged in the contract story. S4 only reads `Config.admin` |

## 3. S1: Send `list.upserted` and `list.removed` for list changes

`api/wire.change_event` returns `None` for a list change today. This story maps
it, so the stream carries list events as soon as E2.5 makes the local copy
publish them. Nothing in `calcify.state` changes here.

**Rules.**

- `ListAdded(list)` gives `list.upserted` with that list.
- `ListUpdated(before, after)` gives `list.upserted` with the list after the
  change.
- `ListRemoved(list)` gives `list.removed` with the list as it was.
- The task mapping from phase 1 is unchanged.

**Files.** `src/calcify/api/wire.py`, `tests/test_api_wire.py`,
`tests/test_api_events.py`.

**Acceptance criteria.**

1. In `tests/test_api_wire.py`, `change_event` gives the event above for each
   of the three list changes, with the wire `TaskList` as data.
   `test_a_list_change_gives_no_event_yet` is replaced by this test.
2. Every case of `test_each_change_gives_its_event_or_none` passes unchanged.
3. In `tests/test_api_events.py`, a stream whose feed yields a `ListAdded`, a
   `ListUpdated` and a `ListRemoved` gets `list.upserted`, `list.upserted` and
   `list.removed` in that order, each with the list's `id` and `name`. The feed
   is a stand-in written in the test: `State` publishes no list change until
   E2.5, and this story must not depend on it.
4. `change_event` still ends in `assert_never`, so a new kind of change is a
   type error and not a silent `None`.

**Checks.** The scoped checks and end gates in `.claude/review-loop.md`. The
Stalwart gate does not apply.

## 4. S2: Rename, remove and return of members in the database

The database learns what the routes and events need. No route changes
behavior in this story.

**Rules.**

- **Migration.** One new step appended to `MIGRATIONS` marks a member as
  removed. Every member of an existing database stays current, and existing
  sessions stay valid.
- **`members()`** returns current members only, ordered by id as today.
- **`rename_member(member_id, name)`** sets the name of a current member and
  returns the member as it now is. The id and `sub` never change [6.3].
- **`remove_member(member_id)`** marks a current member removed and deletes
  every session of theirs, in one transaction. It returns the member as it
  was. The row stays. The sessions are gone for good: a token issued before
  the removal never works again, also not after the member comes back. Hiding
  the sessions behind the removed mark is not enough.
- Both raise a new `NoSuchMember`, a `LookupError` exported from `calcify.db`,
  for an id that names no current member. That covers an id never given and an
  id already removed. They do not return `None`.
- **`sign_in`** returns the session token together with the member and whether
  they joined by this sign-in. "Joined" means a first sign-in, or the sign-in
  of a removed member, who becomes current again in the same transaction with
  the id and the name the row holds. A sign-in by a current member is not a
  join.
- A sign-in never changes a stored name, so it does not undo a rename, for a
  current member or for one who comes back.
- **A removed id is retired.** The check for a free id looks at every row,
  removed or not. Someone new whose claims give `dana` while a removed `dana`
  exists gets `dana-2`.
- `member_for_token` gives `None` for any session of a removed member. A
  session made by signing in again works.
- Whether the admin may remove themself is not decided here. That is the
  route's rule (S4).
- The callers that read a token take it from the new result: `api/auth.py`,
  `tests/support/api.sign_in` and the `sign_in` helper in
  `tests/test_startup.py`. Both helpers keep returning the token, so their
  callers do not change.

**Files.** `src/calcify/db/`, `src/calcify/api/auth.py` (the one call),
`tests/db/`, `tests/support/api.py`, `tests/test_startup.py` (the one helper).

**Acceptance criteria.** In `tests/db/`, against a real database file.

1. A database file made with the phase 1 schema, holding two members and a
   session, opens under the new schema: `members()` gives both, and the
   session's token still gives its member.
2. After `remove_member`, the member is not in `members()`, and every token of
   theirs gives `None` from `member_for_token`. Another member's session is
   untouched.
3. `remove_member` returns the member with the name they had.
4. `rename_member` returns the member with the new name and the same id.
   `members()` and `member_for_token` then give the new name.
5. `rename_member` and `remove_member` raise `NoSuchMember` for an id never
   given, and for an id that has been removed. `NoSuchMember` is a
   `LookupError`.
6. After a rename, signing in again with the same `sub` and the provider's
   original name leaves the new name in place.
7. With `dana` removed, a sign-in by a different `sub` whose claims give `dana`
   makes the member `dana-2`. `dana`'s row still has its `sub`.
8. With `dana` renamed and then removed, a sign-in with `dana`'s `sub` gives a
   working session for a member with id `dana` and the name set by the rename.
   `members()` holds them again.
9. `sign_in` reports a join for a first sign-in and for a return after
   removal, and no join for a second sign-in by a current member.
10. Removing a member and reopening the database file keeps them removed and
    keeps the id retired.
11. Every test in `tests/db/test_database.py`, `tests/test_api_sign_in.py` and
    `tests/test_startup.py` that passed before still passes, with assertions
    unchanged except where they read the token from the new result.
12. **Old sessions stay dead.** A member has two sessions, is removed, and
    signs in again with the same `sub`. Both tokens issued before the removal
    still give `None` from `member_for_token`, and the token from the new
    sign-in gives the member.

**Checks.** The scoped checks and end gates. The Stalwart gate applies, because
`tests/test_startup.py` uses the `caldav_server` fixture.

## 5. S3: Send `member.upserted` and `member.removed` on the stream

Member changes reach every open stream, and a sign-in is the first of them.

**Rules.**

- Every change to the members goes through one place in `calcify.api`, which
  makes the change in the database and then tells every open stream. This
  story routes sign-in through it and gives it rename and remove, which S4's
  handlers call. Nothing in `calcify.api` calls `Database.sign_in`,
  `rename_member` or `remove_member` any other way.
- It is built with the database it changes, and reached through a new
  `Context` field. `calcify.app` and the `attached` fixture in
  `tests/conftest.py` each build it from the database they already hold, a
  one-line edit in each. It is not a field with a default: a default could not
  see the database, and the callers would have to pass the database on every
  call. Tests that derive a context with `replace` keep the same object.
- The fixture builds it outside any event loop, and each test then serves the
  app on a loop of its own. So building it must not bind it to a loop.
- **Events** (phase plan 1.3):
  - A sign-in that is a join sends `member.upserted` with the member. A
    sign-in by a current member sends nothing.
  - A rename sends `member.upserted` with the member as it now is. A rename
    to the name the member already has still succeeds and still sends it: an
    upsert repeated is harmless, and the database need not report whether the
    name changed.
  - A removal sends `member.removed` with the member as it was.
  - A change that fails in the database sends nothing.
- **Snapshot and events in step.** The members in a stream's snapshot and the
  member events after it are taken so that no member change is missed or
  repeated: a change is either in the snapshot or arrives as an event, never
  both and never neither. This holds while the database call of either side
  is still running on another thread.
- The member events and the task and list events share one stream. No order
  is promised between a member event and a task event, so a `task.upserted`
  may name an assignee whose `member.upserted` has not arrived yet; the client
  shows that id as unknown until it does [3.1].
- **The removed member's own streams** end as soon as the removal is told to
  them, without sending them the event. The session check at each keep-alive
  stays as it is, as the backstop the phase plan names.
- A stream that falls too far behind on member changes is ended, as it is for
  task changes, and the client reconnects for a fresh snapshot. The limit is a
  named constant.
- Keep-alives, stopping, and the end of the task changes behave as in phase 1.
- The member change types live in `calcify.api`. `calcify.model` is not
  changed.

**Files.** `src/calcify/api/` (`events.py`, `auth.py`, `context.py`, and a new
module for the member changes), `src/calcify/app.py` and `tests/conftest.py`
(the line in each that builds the `Context`), `tests/test_api_events.py`,
`tests/test_api_sign_in.py`, and a new test file for the new module if its
tests don't belong in those.

**How the tests sign in.** Criteria 1, 2, 6, 8, 9 and 14 need a sign-in and an
open stream in one test. The stream is served by uvicorn on the test's own
event loop (`serving` in `tests/support/event_stream.py`), so the sign-in must
reach the same served app: the test requests `GET /auth/login` and
`GET /auth/oidc/callback` with the async client, against the
`identity_provider` fixture. Those are the two routes on `main` today
(`api/auth.py`); only the callback is under `/auth/oidc/`, and this story adds
no route. It does not use `_browser` or `_sign_in` from
`tests/test_api_sign_in.py`. Those use `TestClient`, which runs the app on
another thread's loop, and a sign-in made there would tell the streams from the
wrong loop. Two things follow:

- The served app is reached over plain http. With the `attached` fixture's
  https `public_url` the sign-in cookie is `Secure` and the client won't send
  it. The test overrides the `public_url` fixture with an http address, or
  passes the cookie by hand.
- The helper that signs in over the served app is written in the test file.
  `tests/support/` does not change in this story.

Criteria 3, 4, 5, 7, 10, 11, 12 and 15 call the new module directly, on the
served app's loop.

**How criteria 8 and 9 hold a database call.** Each test wraps one method of
the context's database, as `test_a_failure_to_read_the_members_is_a_500` does
with `monkeypatch`. The wrapper runs the real method to its end, then waits on
a `threading.Event` the test sets, and only then returns the real result. So
the hold sits after the query or the transaction has done its work and before
the caller sees the answer. It blocks the worker thread the call runs on, never
the event loop. A hold placed before the real call checks nothing: the other
side then simply runs first.

Before the test releases a hold it waits for the side in flight to finish, or
for `SETTLE_SECONDS`, whichever comes first. `SETTLE_SECONDS` is a named
constant in the test file, well under `LIMIT_SECONDS` (about half a second).
Under an implementation that locks, the side in flight cannot finish while the
other is held, so the wait runs out and the test goes on; that is a pass, not
a failure. Under one that does not lock, the side in flight finishes inside
the wait, and that is the interleaving the test exists for.

**Acceptance criteria.**

1. With a stream open, a first sign-in by a second person through
   `GET /auth/oidc/callback` on the served app puts `member.upserted` on the
   stream with their id and name. The test uses the `identity_provider`
   fixture with `DANA` and `SAM`.
2. A second sign-in by a current member puts no member event on the stream.
3. With two streams open, a rename made through the new module puts
   `member.upserted` with the new name and the same id on both.
4. A removal made through the new module puts `member.removed`, with the
   member as it was, on another member's stream.
5. The removed member's own stream ends within the test's time limit, with
   `keep_alive_seconds` set far above that limit, so the test can't pass on the
   keep-alive check. It gets no `member.removed`.
6. After a removal, a sign-in by the same person puts `member.upserted` with
   the same id and the name they last had on another member's stream.
7. A stream opened after a rename has the new name in its snapshot and gets no
   member event for it. One opened after a removal has no such member in its
   snapshot.
8. **Not missed.** In order:
   1. The test starts the request for a stream as a task. The stream's read
      of the members is held after its query has run and before it returns,
      so the list it will return does not hold the new person. The test waits
      until the hold is reached.
   2. It starts a first sign-in by a new person on the served app, as a task.
   3. It waits for the sign-in's answer (the callback's response) or for
      `SETTLE_SECONDS`, whichever comes first.
   4. It releases the read, waits for the sign-in's answer if it has not come,
      and reads the stream.

   The new member is in the snapshot, or in exactly one `member.upserted`
   after it, and not both and not neither. An implementation that reads the
   members and subscribes afterwards must fail this test: the sign-in commits
   and tells the streams during step 3, before the stream has subscribed.
9. **Not repeated.** In order:
   1. The test starts a first sign-in by a new person as a task. The
      database's `sign_in` is held after it has done its work, so the member
      is committed, and before it returns to its caller. The test waits until
      the hold is reached.
   2. It starts the request for a stream as a task.
   3. It waits for the stream's response headers or for `SETTLE_SECONDS`,
      whichever comes first.
   4. It releases the sign-in, waits for the sign-in's answer, and reads the
      stream.

   The same holds: the snapshot or exactly one event. An implementation that
   subscribes, reads the members and answers without regard to a sign-in in
   flight must fail this test: its snapshot holds the member, and the sign-in
   then tells it again.

   The test must not require the stream to open before it lets the sign-in
   go. An implementation that holds one lock over a change and its telling,
   and over the read and the subscribing, is a fair one, and under it the
   stream cannot answer until the sign-in is through. That is why step 3 has
   a time limit and is not an assertion.

   In both tests "exactly one" is shown, not assumed from silence: after the
   outcome the test makes one more member change through the new module (a
   rename of another member) and sees that its event is the next member event
   on the stream. Neither test asserts which side won.
10. A rename or removal of an id that names no current member raises
    `NoSuchMember` and no stream gets an event.
11. A subscriber that reads nothing while more member changes than the limit
    are made has its changes ended, and later changes are not queued for it.
12. Leaving a stream releases its member subscription: after the client
    disconnects, the new module holds no subscriber for it. The test reads
    this through a counter or a public property, not a private attribute.
13. `test_a_failure_to_read_the_members_is_a_500` still passes, and so does
    every other test in `tests/test_api_events.py`, with assertions unchanged.
14. When the database fails during a sign-in, the callback answers 500 as
    today and no stream gets an event.
15. **A stream that fell behind on member changes closes.** In
    `tests/test_api_events.py`, the twin of
    `test_the_response_ends_when_the_changes_do`: with a stream open and its
    snapshot read, the new module ends that stream's member subscription for
    falling behind. The response then ends within the test's time limit, with
    `keep_alive_seconds` far above that limit (`LIMIT_SECONDS * 6`, as the
    neighbouring tests use), and the stream's task subscription is released
    (`feed.left` reaches 1). A stream opened afterwards has the changed
    members in its snapshot. A stream loop that treats the end of the member
    changes as "no more member events" and keeps serving task events fails
    this test.

    The stream loop reads its member changes as they come, so a burst of
    renames through the served app may never overrun it. The test brings the
    end about by a public way: for example a context whose member changes are
    built with a limit of zero, so the first change ends every subscriber, or
    changes made on the loop without yielding to it. It does not reach into a
    private attribute. The signal must be the one criterion 11 checks, not
    the removal of criterion 5.

**Checks.** The scoped checks and end gates. The Stalwart gate does not apply:
these tests use the in-memory store.

## 6. S4: Admin routes to list, rename and remove members

The three stubs in `api/members.py` become real, behind an admin check, and the
design's API table gains them.

**Rules.**

- `Context` gains `admin: MemberId | None`, default `None`. `calcify.app`
  passes `config.admin`.
- **The admin check** is one dependency on the members router. The signed-in
  member is the admin when `Context.admin` is set and equals their id. Anyone
  else gets 403. With no `admin` in the config, or while nobody current has
  that id, everyone gets 403 (phase plan 1.4).
- **Order of refusals:** 401, then 403, then 422 for a body that is not a
  valid `MemberPatch`, then 404, then 409. A non-admin gets 403 whatever else
  is wrong with a request whose body is JSON.
- **A body that is not JSON at all** is outside that order. FastAPI reads the
  body before it runs any dependency, so such a `PATCH` is 422 for anyone,
  signed in or not, as on every route with a body since phase 1. The handler
  does not read the body itself to change this, and no criterion pins it. It
  tells the caller nothing about the members.
- `GET /members`: 200 with every current member, ordered by id.
- `PATCH /members/{id}` with `{"name": "..."}`: 200 with the member as it now
  is, and `member.upserted` on every stream. 404 for an id that names no
  current member. 422 for an empty name, a missing name or any other key, as
  `MemberPatch` already refuses. The name is stored as sent.
- `DELETE /members/{id}`: 204, and `member.removed` on the other members'
  streams. 404 for an id that names no current member, which includes a second
  `DELETE` of the same id. 409 when the id is the admin's own.
- After a removal the member's next request gets 401 and their streams end
  (S3). Tasks assigned to them are not touched: nothing here writes to CalDAV.
- An id in the path is never refused for its form: one that could not be a
  member id is 404.
- **`tests/test_api_stubs.py`.** The three member routes leave `CASES` and
  join `IMPLEMENTED`. Their rows in `test_a_route_has_its_shapes` stay.
  `test_a_rename_takes_only_a_name` moves to `tests/test_api_members.py` and
  signs in as the admin, because a non-admin now gets 403 before the body is
  read. The 401 cases the member routes lose with `CASES` are written in
  `tests/test_api_members.py`.
- **Design section 7.3** gains the three calls in its table: `GET /members`
  (every member), `PATCH /members/{id}` (rename a member; the id does not
  change) and `DELETE /members/{id}` (remove a member; tasks assigned to them
  keep the id), each marked admin only. No other section of the design is
  edited. The rules a removal follows stay in the phase plan.

- **How the tests sign members in.** `tests/support/api.sign_in` signs in one
  fixed person today, `Identity('sub-1', 'Dan')`, whose member id is `dan`.
  This story gives it an optional second argument, the identity, with that
  person as the default, so every caller of today is unchanged. The tests in
  `tests/test_api_members.py` use it for each member they need:
  - The admin is the default person. The tests set `admin` to `dan`.
  - The others are identities the test names, such as
    `Identity('sub-2', 'Sam')` for `sam` and `Identity('sub-3', 'Ana')` for
    `ana`.

  The helper calls the database directly and so goes round the S3 module: no
  stream is told. That is allowed only while no stream is open. A test signs
  in everyone it needs before it opens a stream, and criterion 12's second
  sign-in is made with every stream closed. A sign-in that a stream must see
  goes through the served app's callback, as in S3.

**Files.** `src/calcify/api/` (`members.py`, `context.py`, `session.py` if the
check lives there), `src/calcify/app.py`, `tests/test_api_members.py` (new),
`tests/support/api.py` (the optional identity on `sign_in`),
`tests/test_api_stubs.py`, `tests/test_startup.py` (criterion 14) and
`docs/design/2026-11-21-caldav-storage.md`.

**Acceptance criteria.** In `tests/test_api_members.py` unless another file is
named. Tests set the admin by attaching a `Context` with `admin` set to `dan`,
the id of the helper's default person, except where a criterion says
otherwise.

1. Without a session, and with each kind of dead session from the `dead_token`
   fixture, each of the three routes answers 401.
2. A signed-in member who is not the admin gets 403 from each of the three
   routes.
3. With no `admin` in the `Context`, every member gets 403 from each route.
   With `admin` naming an id nobody has, the same.
4. A non-admin's `PATCH` with a JSON body that is not a valid `MemberPatch`
   (`{}`), and a non-admin's `PATCH` and `DELETE` on an id that names nobody,
   are 403, not 422 or 404. Without a session the same `PATCH` with `{}` is
   401.
5. The admin's `GET /members` is 200 with both members, ordered by id, each
   with `id` and `name` and nothing else.
6. The admin's `PATCH` is 200 with the new name and the same id. `GET
   /members` and the renamed member's `GET /me` then give the new name.
7. The admin's `PATCH` with `{}`, `{"name": ""}` or `{"name": "Sam", "id":
   "sam"}` is 422, and it is 422 on an id that names nobody too, so 422 comes
   before 404.
8. The admin's `PATCH` and `DELETE` on an id that names nobody are 404.
9. The admin's `DELETE` of another member is 204 with no body. The member is
   gone from `GET /members`, their `GET /me` is 401, and a second `DELETE`
   and a `PATCH` on their id are 404.
10. The admin's `DELETE` of their own id is 409. They are still in `GET
    /members` and their session still works.
11. Three members are signed in before any stream is open: the admin `dan`,
    `sam` who is renamed and removed, and `ana`. With a stream open for each,
    a rename of `sam` puts `member.upserted` on the streams of `dan` and
    `ana`, and a removal puts `member.removed`, with the member as it was, on
    both. `sam`'s stream ends. The test runs against the served app, as the
    tests of S3 do, and makes the rename and the removal with the async
    client. It signs the three in with `tests/support/api.sign_in`, passing
    the identity for `sam` and `ana`; that needs no provider.
12. After being removed, the member signs in again with the same identity,
    with no stream open: `GET /me` gives the same id and the name the admin
    set, and `GET /members` holds them again. The cookie they held before the
    removal still gets 401 from `GET /me`.
13. In `tests/test_api_stubs.py`, `test_every_route_has_a_case` passes with the
    three member routes in `IMPLEMENTED`, and no member route raises
    `NotImplementedError`.
14. In `tests/test_startup.py`, calcify started as its own process from a
    config file whose `admin` is the signed-in member's id answers that
    member's `GET /members` with 200. Started without the key, it answers 403.
    This is the one test that shows `calcify.app` passes the key on.
15. The table in design section 7.3 lists the three routes. The diff of the
    design touches section 7.3 only.

Criterion 15 is checked by the reviewer reading the diff; the rest are tests.

**Checks.** The scoped checks and end gates. The Stalwart gate applies, because
criterion 14 is a test in `tests/test_startup.py`, which uses the
`caldav_server` fixture.

## 7. Choices this plan makes

The phase plan leaves these open. None changes the design or the contract.

- A rename to the same name sends `member.upserted` again (S3).
- A removed member's own streams end at once and are not sent their own
  `member.removed` (S3). The phase plan asks only that they close by the next
  keep-alive.
- `sign_in` reports a join; rename and remove raise `NoSuchMember` and never
  return `None` (S2).
- A name is stored as sent. Only what `MemberPatch` refuses is 422, so a name
  of spaces is accepted (S4). Tightening that is a change to the contract's
  schema, which is the Domain lane's.
- The member routes go in the design's 7.3 table, not 7.2, whose calls all
  return an ETag (S4).
- No order is promised between member events and task events (S3).
- A removal deletes the member's sessions for good, so coming back needs a
  new sign-in on every device (S2).
- The phase plan's "403 whatever else is wrong with the request" (1.3) is
  kept for a body that is JSON. A body that is not JSON is 422 for anyone, as
  FastAPI has answered since phase 1 (S4).
- The member changes are built with the database and passed into the
  `Context` by `calcify.app` and the `attached` fixture (S3).

## 8. Not in this epic

- The task routes, and the 422 for an assignee who is not a current member.
  E2.2 reads the current members with `Database.members()`, which after S2
  leaves removed members out.
- Publishing list changes from the local copy. E2.5.
- Saying in `GET /me` whether the member is the admin (phase plan, section 4).
- Deactivating a member. Dropped from the design.

## 9. Findings of the refute round

None changes the design.

| Finding | Handled |
| --- | --- |
| S2: nothing stops a removed member's old sessions from working again when they come back | Accepted. The S2 rule now says the sessions are gone for good and that hiding them is not enough. S2 criterion 12 checks it in `tests/db/`, and S4 criterion 12 checks the old cookie over HTTP |
| S4: "401, then 403, then 422" does not hold for a body that is not JSON | Accepted, by option (a). The order is narrowed to a body that is JSON. A body that is not JSON is 422 for anyone, as since phase 1; the handler does not read the body itself. S4 criterion 4 names the JSON body and adds the 401 case. Declared in section 7 |
| S3: the sign-in tests must run on the served app, and criterion 9 as worded cannot be met by a locking implementation | Accepted, both points. S3 has a new part, "How the tests sign in": the callback is requested from the served app with the async client, not through the `TestClient` helpers, with an http `public_url` or the cookie passed by hand. Criteria 8 and 9 now start the other request in flight and never wait for the stream to open first. S4 criterion 11 says the same |
| S3: a `Context` field with a default forces the module to be built without its database | Accepted, by the first option. S3 builds the module with the database in `calcify.app` and in the `attached` fixture, one line each, and both files are in S3's list. Section 1 says why `tests/conftest.py` is this lane's to edit there |
| The main checkout is 10 commits behind the base | Accepted as a note to the run, in "Base" at the top: fast-forward local `main` before S1's worktree is cut. Nothing in the stories changes |
| Checked and found sound | Nothing to change |

Second round:

| Finding | Handled |
| --- | --- |
| S3 criteria 8 and 9 can be met by tests that pass against the broken implementations they exist to catch | Accepted. S3 has a new part, "How criteria 8 and 9 hold a database call": the hold sits after the real call has done its work and before it returns, in both tests. Before releasing, each test waits for the side in flight or for the named `SETTLE_SECONDS`, whichever comes first: the sign-in's answer in 8, the stream's response headers in 9. Both criteria are now numbered steps, each names the implementation it must fail, and "exactly one" is shown by a marker change |
| S4 criterion 11 names a sign-in helper that can only sign in one person | Accepted, by the second option. `tests/support/api.py` joins S4's files and `sign_in` gains an optional identity. S4 says the helper goes round the S3 module and may be used only with no stream open. The admin id the tests set is named: `dan`. Criteria 11 and 12 name their members |
| S3 names a login route that does not exist | Accepted. The path is `GET /auth/login`, as in `api/auth.py` on `main`. The plan says only the callback is under `/auth/oidc/` and that S3 adds no route. No story bead existed yet, so the bead text is right from the start |
| No criterion shows the HTTP stream ending when its member subscription is ended for falling behind | Accepted. S3 criterion 15, in `tests/test_api_events.py`, the twin of `test_the_response_ends_when_the_changes_do`: the response ends with the keep-alive far above the limit, and a new stream gets a fresh snapshot |
