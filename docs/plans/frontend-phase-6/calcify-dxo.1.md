# E6.1 App frame, sign-in and live data: epic plan

Epic: `calcify-dxo.1` (lane Shared). Date: 2027-01-01. Revised after the
refuters; section 6 says how each finding was handled.

After this epic a member signs in on a phone, moves between four screens and signs
out, and the app holds the household's live state for the dashboard to draw.
Running calcify serves the real client.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md) and
the [phase plan](README.md), whose section 3 is the contract. Numbers in brackets
are design sections. It is planned against `main` at `bee59e3`.

## 1. Stories

Each is stacked on the one before it. iPhone is 393x852. No story needs the Duo
sizes: `Main` has no layout of its own there, and the nav on the Duo is E6.3's.

| Key | Story | Loop | Boards | Sizes | Duo | Browser test |
| --- | --- | --- | --- | --- | --- | --- |
| S1 | Build the web client into the server's package | full | None | None | No | No |
| S2 | Have browsers check the index page again on every load | backend | None | None | No | No |
| S3 | Add the style tokens, the font and the base styles | full | None | None | No | No |
| S4 | Add typed calls to the server and a reader for its event stream | full | None | None | No | No |
| S5 | Keep the household's live state in one store that reconnects | full | None | None | No | No |
| S6 | Open the app signed in or signed out | frontend | `Main` | iPhone | No | No |
| S7 | Add the frame, the nav and the four screens | frontend | `Main` | iPhone | No | No |
| S8 | Say on screen that the connection is lost | frontend | `Main` | iPhone | No | No |
| S9 | Show who is signed in on Admin, and sign out | frontend | `Main` | iPhone | No | No |
| S10 | Browser test for app frame, sign-in and live data | light | None | None | No | Yes |

`Main` settles only the nav and the frame. The signed-out page, the notice and Admin
have no board and are held to `web/STYLE.md`. The dashboard's cards, tabs and filter
button are E6.2's, and their absence is not a finding here.

## 2. Settled for this epic

### The build (S1)

- `npm run build` writes into `src/calcify/web/`: `index.html` and `assets/`. Both
  are in `.gitignore`. `sign-in-failed.html` stays there, tracked and written by hand.
- The folder is outside Vite's root and holds a tracked file, so Vite must not empty
  it. The build removes only the old `assets/` first, so that files of earlier builds
  do not pile up in a wheel.
- Today's placeholder is renamed `not-built.html` and stays tracked. `frontend.py`
  answers with it where it would answer with the index page and there is no
  `index.html`. It looks on each request. This keeps `/` a 200 HTML page without a
  build, which `tests/test_startup.py` and `phase_tests/test_phase_5.py` rely on.
  With a build, no answer changes, so this is packaging and stays in the full loop,
  where the phase plan puts it.
- `uv build` takes in files that git ignores. This was tried with uv 0.14.0: the
  sdist and the wheel both held `index.html` and `assets/`.
- The browser test stack no longer makes a copy. A stack that is already running
  serves whatever was last built in its checkout, so the line in
  `.claude/review-loop.md` saying that it keeps its build changes.
- The dev server also proxies `/sign-in-failed.html`. Without that, a failed sign-in
  through it lands on the app's own index page.

### Calls and live state (S4, S5)

- **Types are written by hand** to match `src/calcify/api/schemas.py`. The stream's
  events are not in the OpenAPI document, so generating types would cover only half.
  Client and server ship together, so answers are not validated at run time. Data of
  an event that is not JSON counts as a lost stream.
- **Calls:** `GET /api/me`, `POST /auth/logout`, `GET /api/tasks/finished` with
  `since`, and the stream. The finished call is used first by E6.2; it is here
  because the Shared lane owns the calls. A 401 is its own kind of error, apart from
  every other failure.
- **The state is one of three:** starting, signed out, or signed in. Signed in holds
  who it is (from `/api/me`) and the household, which is absent until the first
  snapshot. Starting and signed in also say whether the connection is lost.
- **The household** is the snapshot's members, lists, templates, open tasks and
  timezone, changed by every event in [7.1]. A task is known by its list and uid
  together.
- **One attempt** is `/api/me`, then the stream, every time. Both are under the same
  retries, the same 60 second limit and the same rule for a 401. So the app also
  recovers when the server is down as it opens.
- **Why `/api/me` is asked on every attempt:** the snapshot does not say whose session
  it is, and all tabs share one cookie. While one tab sleeps, another can sign out
  and sign in as somebody else. The member the newest answer names replaces the one
  held, as soon as it arrives. The household held stays until the next snapshot, as it
  is the same for every member. During a reconnect the state stays signed in; it does
  not go back to starting.
- **A stream ends in one of two ways.** It *ends cleanly* when the server finishes the
  response, and it *breaks* when reading it fails or it is silent past the limit. The
  server never sends a 401 on an open stream: when the session ends or the member is
  removed it finishes the response, and only the next request gets the 401. It
  notices an ended session at a keep-alive, so up to 20 seconds late.
- **After a clean end the store tries again at once,** and the connection does not
  count as lost while that attempt runs. So an ended session goes straight to the
  signed-out page, as the phase plan asks. If the attempt fails with anything but a
  401, the connection is lost from then on.
- **No tight loop:** if the stream opened by such an at-once attempt itself ends
  cleanly within 5 seconds of opening, the connection is lost and the normal retries
  apply. So does a stream that ends before its snapshot. The 5 seconds are a timer's
  and not `Date.now()`'s, as the browser tests hold that clock still.
- **Retries** come after 1, 2 and then every 5 seconds. A snapshot starts the count
  again. The cap is low because a household is a handful of browsers.
- **The connection is lost** from the moment an attempt fails, a stream breaks, or one
  of the two cases under "No tight loop" happens, until the next snapshot.
- **The 60 seconds are over when either a timer or `Date.now()` says so.** A phone can
  hold back its timers while it sleeps, and the browser tests hold the clock still.
  When the page becomes visible the store checks the limit at once, and if it is
  waiting to retry it retries at once.
- **What screens are told:** the state, and a subscription that announces each
  snapshot and each `task.removed`, after the state holds it. A 401 shows as the
  signed-out state.
- **Any 401 signs out,** from any typed call, including ones later epics add. Nothing
  held is kept, and an answer or event still on its way is ignored.
- The store is made and started in `main.tsx`, outside React, and given to the
  components. React's strict mode must not open a second stream.

### Screens (S6 to S9)

- **Addresses:** `/` Dashboard, `/chores` All chores, `/new` New, `/admin` Admin. Any
  other address goes to `/`. `react-router` does the routing; later phases need pages
  with ids in the address.
- **Headings:** "Chores" on the Dashboard, as on `Main`; "All chores", "New" and
  "Admin" on the others.
- **The signed-out page** shows at whatever address is open and does not change it.
  Its heading is "Calcify". "Sign in" is a real button that goes to `/auth/login`.
- **The name on Admin** comes from the household's members. Before the first snapshot,
  or when the household held does not have the member, it is the one `/api/me` gave.
- **The notice** says "No connection. Trying to reconnect…". In the frame it is a
  strip between the screen and the nav, so the screen's heading does not move. It is
  announced to screen readers.
- **`sign-in-failed.html` keeps its plain look.** It must work without the client's
  code and without a build, so it cannot use `tokens.css`, and copied values would
  drift from it. Its unstyled look is not a finding. It goes to Dan at the gate.

## 3. The stories

### S1 Build the web client into the server's package

Loop full. No boards, no screen sizes.

`npm run build` puts the client in `src/calcify/web/`, as settled in section 2, and
`tests/support/browser_stack.py` serves that folder with no overlay. The README says
how to get a calcify with the real client, and no longer calls the front end a
placeholder. The Frontend section and the never-commit list of
`.claude/review-loop.md` follow. `web/playwright.config.ts` is set to one worker,
because the browser tests share one household.

Files: `web/vite.config.ts`, `web/package.json`, `web/playwright.config.ts`,
`.gitignore`, `src/calcify/web/`, `src/calcify/frontend.py`,
`tests/test_frontend.py`, `tests/support/browser_stack.py`, `README.md`,
`.claude/review-loop.md`, `.github/workflows/browser.yml`.

Acceptance:

1. From a clean checkout, the one command the README gives, then `uv run calcify`
   with a config, serves the built client at `/`, and its script and styles load.
2. After the build `git status --porcelain` is empty. A second build with changed
   source leaves only its own files in `assets/`, and `sign-in-failed.html` is still
   there.
3. `uv build` after it gives a wheel that holds `index.html`, every file of `assets/`
   and `sign-in-failed.html`. `browser.yml` checks this after the browser tests.
4. Without a build and without Node, `uv run pytest` and the lint and type checks
   pass, and `/` answers 200 with the page that says the client is not built. A unit
   test covers a folder with and one without `index.html`. `tests/test_frontend.py`
   passes both before and after a build.
5. `/sign-in-failed.html` answers with the failed page with and without a build, and
   through the dev server.
6. `browser_stack.py` makes no copy and does not call `serve_front_end`. The two
   browser tests already there pass unchanged in CI.
7. Playwright runs with one worker, also when it is given several files.
8. `.claude/review-loop.md` says where the build goes, that it is never committed,
   and that a running stack serves the last build of its checkout.

### S2 Have browsers check the index page again on every load

Loop backend. No boards, no screen sizes.

After an upgrade a browser must not keep the old index page, which names script files
that are gone. The index page says `Cache-Control: no-cache`. Only
`src/calcify/frontend.py` and `tests/test_frontend.py` change.

Acceptance, all by unit test without a browser:

1. `GET` at `/`, at `/index.html` and at a path that falls back to it, such as
   `/admin`, answers 200 with `Cache-Control: no-cache` and an `ETag`. `HEAD` gives
   the same headers.
2. Asked again with that `ETag` in `If-None-Match`, each answers 304 with the same
   `Cache-Control` and no body.
3. With the index page changed since, the old `ETag` gets 200 and the new page.
4. The page served where there is no build follows 1 and 2 as well, at `/` and
   `/admin`.
5. Other files, such as a script, and the 404s under `/api` and `/auth` do not get the
   header.

### S3 Add the style tokens, the font and the base styles

Loop full. No boards, no screen sizes.

`web/src/tokens.css` holds every token of `web/STYLE.md`. New tokens, such as those
for the font, its weights and the nav icons' two stroke widths, go there as the style
file says. Inter comes from an npm package and is served by calcify, so the app asks
no other host for anything. A base stylesheet sets the page's font, colours and box
sizing from the tokens. Components use CSS modules. `index.html` lets the page reach
the screen's edges, so that safe areas can be used.

Acceptance:

1. Every token named in the tables and text of `web/STYLE.md` is in `tokens.css` with
   the value given there, and is defined nowhere else. The reviewer compares the two
   files, once, in this story. No test ties them together: the values in `STYLE.md`
   are only where the tokens start, and from here on `tokens.css` holds the current
   ones, which Dan can change alone.
2. `main.tsx` loads the tokens and base styles. In the running app the heading is in
   Inter, `--ink` on `--page`, and weights 400, 600 and 700 are available.
3. Loading the page makes no request to another host.
4. The base styles hold no hard-coded colour or size, and buttons take the page's
   font. The browser's focus outline is kept.
5. The viewport tag has `viewport-fit=cover`.

### S4 Add typed calls to the server and a reader for its event stream

Loop full. No boards, no screen sizes.

`web/src/api/` holds the types, the calls and the stream reader settled in section 2.
The reader turns the bytes of a `fetch` response into typed events [7.1], and tells
its caller of every arrival of bytes, keep-alives included. Nothing uses them yet.

Acceptance, by unit test:

1. The calls send the right method and path and give typed answers. `since` is encoded
   so that an offset with `+` arrives intact.
2. A 401 from any call, and from opening the stream, is its own error. Any other
   status, and a request that cannot be sent, is the other kind.
3. The reader gives the right event for each of the nine names in [7.1].
4. It gives the same events when the bytes are cut anywhere, including inside a
   frame, inside a line and inside a character of several bytes, and when one piece
   holds several frames.
5. A keep-alive gives no event but is reported as bytes. An event with an unknown name
   is skipped. Data that is not JSON is an error.
6. Aborting the request ends the reader and leaves nothing open. The caller can tell a
   response that the server finished from one that broke off with an error.
7. The types match `schemas.py` field by field for `Member`, `Me`, `TaskList`, `Task`,
   `FinishedTask`, `Template`, `Snapshot` and `TaskRemoved`, including what can be
   null. The reviewer compares them.

### S5 Keep the household's live state in one store that reconnects

Loop full. No boards, no screen sizes.

`web/src/live/` holds the store settled in section 2 and a React hook that reads it.
The app starts using it in S6.

Acceptance, by unit test, with fake timers and a stand-in for `fetch`, and no waiting:

1. It starts as starting. After `/api/me` and a snapshot it is signed in, connected,
   and holds all of the snapshot.
2. Each upsert adds or replaces one whole object and each removal takes one out. Two
   lists can hold the same uid. A second snapshot replaces everything.
3. A stream that drops after it has opened, in each way:
   - It breaks: the connection is lost at once, what was held stays, retries come
     after 1, 2, 5 and 5 seconds, and the new snapshot replaces what was held and ends
     the lost state.
   - It ends cleanly and the next attempt works: that attempt starts at once, without
     the clock moving, and the connection is never lost. The new snapshot replaces
     what was held.
   - It ends cleanly and the next attempt fails, at `/api/me` or at the stream, with
     anything but a 401: the connection is lost from that failure, what was held
     stays, and the retries above follow.
   - It ends cleanly before its snapshot, or within 5 seconds of being opened by an
     at-once attempt: the connection is lost and the next attempt waits 1 second. Once
     such a stream has been open longer, a clean end is tried again at once as before.
4. An ended session, in the order the server gives it: an open stream ends cleanly,
   then the next request gets a 401. The state goes from signed in to signed out, and
   a listener that records every state sees none in which the connection is lost. The
   outcome is the same when `/api/me` answers and the stream gets the 401, for a 401
   at the first `/api/me`, and for one from another call. Afterwards nothing is held,
   and no more requests are made however far the clock moves.
5. Every attempt asks `/api/me` before it opens the stream.
   - A failure other than a 401 as the app opens: still starting, connection lost,
     tried again. The same failure on a reconnect: still signed in, with what was
     held, connection lost, tried again.
   - Teela is signed in, the stream drops, and on reconnect `/api/me` gives Dan: the
     state says Dan as soon as that answer is in, and still does after the snapshot.
     It is never Teela again. This holds after a clean end and after a break.
6. A stream that stays open but goes silent: after 60 seconds its request is aborted,
   the connection is lost and the store connects again. The same holds for a request
   that never gets its first bytes, `/api/me` included. It also holds with
   `Date.now()` standing still while timers run.
7. A stream that carries only keep-alives for several minutes stays connected.
8. With timers held back and the clock past the limit, the page becoming visible ends
   the silent stream at once. Becoming visible while waiting to retry retries at once.
   Becoming visible on a healthy stream does nothing.
9. A listener is told of each snapshot, the first one and those after a reconnect, and
   of each `task.removed` with its list, uid and reason, and finds the state already
   changed. It can stop listening.
10. Signing out calls `/auth/logout`. On success, or on a 401, the stream is aborted
    and the state is signed out. On any other failure the caller is told, and the
    member is still signed in with the stream still open.
11. At no time are two streams open.

### S6 Open the app signed in or signed out

Loop frontend. Board `Main`. iPhone only.

`main.tsx` starts the store, and the app shows what its state calls for: a page while
it opens, the signed-out page, or the app. Signed in, the app is still the
"Calcify" heading until S7.

Flows: open the app without a session; press "Sign in" and come back signed in from
the identity provider; open it with a session; have the session end while it is open.

Acceptance:

1. **Signed out:** the page shows the heading "Calcify" and a "Sign in" button, and no
   nav. The button is at least `--size-button` high. It leads to the identity
   provider, and "Authorize as teela" comes back to the app signed in.
2. **Loading:** until it is known who is signed in, the page says "Loading…". The
   signed-out page does not flash up for a member with a session.
3. **Failed:** with `/api/me` blocked, the page says "No connection. Trying to
   reconnect…", with no "Sign in" button. Once it is let through, the app opens
   without a reload.
4. **Session ended:** sign out in a second tab of the same browser. Within about 20
   seconds, which is when the server notices, the first tab changes to the signed-out
   page without a reload. "No connection. Trying to reconnect…" does not show on the
   way.
5. The signed-out page shows at any address, such as `/admin`, and after a reload.
6. Strict mode opens one stream, not two.
7. Every colour and size is a token. Nothing scrolls sideways at 393x852.
8. The browser tests already there pass unchanged in CI.

There is no empty state: these pages list nothing.

### S7 Add the frame, the nav and the four screens

Loop frontend. Board `Main`, its nav and frame. iPhone only.

Signed in, the app is a screen over a bottom nav, with the addresses and headings of
section 2. All four screens are placeholders with a heading and a short line saying
that the screen is not there yet. `signIn` in `web/browser-tests/fixtures.ts` waits
for the nav in place of the "Calcify" heading. That is the one change under
`web/browser-tests/`, and the phase plan allows it.

Flows: move between the four screens by the nav; reload; go back and forward; open an
unknown address.

Acceptance:

1. The nav is along the bottom, named "Main", with Dashboard, All chores, New and
   Admin in this order, each with its icon and label as on `Main`. Each item is at
   least `--size-nav` high.
2. The current item, and only that one, is marked with `aria-current="page"` and drawn
   in bold with the heavier icon.
3. Pressing an item shows that screen's own heading and makes its item current,
   without reloading the page or reopening the stream.
4. A reload on `/admin` shows Admin again. Back and Forward change the screen and the
   current item. An unknown address shows the Dashboard at `/`.
5. The heading sits in a top bar as on `Main`: `--text-page`, screen sides of 16px and
   a line under it. A screen longer than the page scrolls between the bar and the nav,
   which both stay put.
6. The frame keeps clear of the device's safe areas. The phone outline and the 54px
   and 24px gaps of the board are not drawn.
7. **Loading:** the frame and its screens show as soon as the member is known, before
   the first snapshot. **Failed:** they stay when the stream fails; S8 adds the
   notice. **Empty:** the placeholders say the same whatever the household holds.
8. Signed out there is no nav at any address.
9. Every colour and size is a token. The browser tests already there pass in CI with
   the changed `signIn`.

### S8 Say on screen that the connection is lost

Loop frontend. Board `Main`, its frame. iPhone only.

The frame shows the notice of section 2 while the store says that the connection is
lost.

Flows: lose the stream while using the app; open the app with the stream blocked; get
it back.

Acceptance:

1. With requests for `/api/events` blocked and the page reloaded, the nav is there,
   with "No connection. Trying to reconnect…" just above it.
2. With the requests let through again, the notice goes without a reload, within a few
   seconds.
3. When a stream that is already open breaks, the notice shows at once and the screen
   stays as it was. When it ends cleanly, the notice shows only if the attempt that
   follows at once fails. When a new snapshot arrives, the notice goes. Unit tests
   check these: restarting the seeded stack does not show them, as that throws the
   session away.
4. The nav still works while the notice shows, and the notice covers neither the nav
   nor the end of a scrolled screen.
5. **Loading:** waiting for the first snapshot, with no failure yet, shows no notice.
   **Signed out:** when an open stream ends cleanly and the next request gets a 401,
   the signed-out page shows and the notice never does, not even briefly. A unit test
   checks that order, and signing out in a second tab shows it on screen. If the
   connection was already lost when the 401 comes, as after a phone's sleep, the
   notice is there until the 401 and then goes with the frame. That is right, and not
   a finding.
6. The notice is in a live region, and the heading does not move when it comes or goes.
7. Every colour and size is a token.

There is no empty state: the notice is there or it is not.

### S9 Show who is signed in on Admin, and sign out

Loop frontend. Board `Main`, its frame. iPhone only.

Admin says "Signed in as" and the member's name, with a "Sign out" button under it.
Every member sees the same. Nothing else is on Admin yet, so its placeholder line
goes.

Flows: see who is signed in; be renamed while looking; sign out; fail to sign out and
try again.

Acceptance:

1. Signed in as Teela, Admin says "Signed in as Teela", in one piece of text. Dan sees
   the same screen with his name.
2. When the admin renames the member in another session, the name changes without a
   reload.
3. **Loading:** before the first snapshot, and with the stream blocked, the name from
   `/api/me` shows. After a snapshot the name is the snapshot's. If a reconnect finds
   another member signed in, Admin names that one.
4. "Sign out" shows the signed-out page, and the nav is gone. After a reload it is
   still the signed-out page, and signing in again works.
5. While signing out is under way the button cannot be pressed again.
6. **Failed:** with `/auth/logout` blocked, the member stays signed in and Admin says
   "Signing out failed. Try again." The button works again, and the message goes when
   it is pressed.
7. A long name wraps and does not push the page sideways.
8. Every colour and size is a token, and the button is at least `--size-button` high.

There is no empty state: somebody is always signed in here.

### S10 Browser test for app frame, sign-in and live data

Loop light. No boards, no Duo sizes. This is the epic's browser test.

A test-only PR: one new file, `web/browser-tests/app-frame.spec.ts`, with one test
that walks the epic's part of the phase test against the real server with seed data.
No other file changes.

Acceptance. Screen size 393x852. The steps are the phase plan's; the words in
brackets make a step more exact.

1. Open the app without being signed in. The signed-out page shows, with a "Sign in"
   button and no nav. [S6: its heading is "Calcify".]
2. Open `/auth/oidc/callback`, as if coming back from a sign-in that was never
   started. A plain page says "Signing in failed" and offers "Try again".
3. Press "Try again", and on the identity provider's page press "Authorize as teela".
   The app opens with a nav along the bottom: Dashboard, All chores, New, Admin.
   Dashboard is marked as the current one. [S7: the nav is named "Main", the items
   are in that order, and only Dashboard has `aria-current="page"`. The test says
   nothing of what the Dashboard holds.]
4. Press All chores, then New, then Admin. Each time that screen's own heading shows
   and its nav item becomes the current one. [S7: the headings are "All chores", "New"
   and "Admin".]
5. Reload the page on Admin. Admin is still the screen shown, and it says "Signed in
   as Teela". [S9: matched as the whole text, so that "Teela M" does not pass.]
6. In another session, Dan renames Teela to "Teela M". Without a reload, the screen
   changes to "Signed in as Teela M". [A second browser context signed in as Dan, who
   is the admin, calls `PATCH /api/members/{id}`.]
7. Block the browser's requests for the event stream and reload the page. The nav is
   there, with a notice that the app is trying to reconnect. [S8: "No connection.
   Trying to reconnect…".]
8. In the other session, Dan renames Teela back to "Teela", then the requests are let
   through again. Without another reload, the notice goes and the screen says "Signed
   in as Teela". [S5: a retry comes at most 5 seconds after the last one failed, so
   this wait on the screen is given a limit well above Playwright's 5 seconds.]
9. Press "Sign out". The signed-out page shows and the nav is gone. Reload: still the
   signed-out page.

Also:

- The test waits only on what the screen shows, never on a timer or a sleep: no
  `waitForTimeout`, no `setTimeout` and no loop on a delay. A limit on how long an
  expectation may take is not a wait.
- It never reloads in steps 6 and 8.
- Teela is named "Teela" again afterwards, even when the test fails part way.
- It passes when run by name against the seeded stack, twice in a row against the
  same one. The whole suite passes in CI.

## 4. The phase plan's unit tests for this epic

| Phase plan, section 4 | Story |
| --- | --- |
| A stream that drops after it has opened | S5, 3; on screen S8, 3 |
| A 401 from the stream after it was open, and from `/api/me` | S5, 4, in the order the server gives it: the stream ends, then the next request gets the 401; on screen S6, 4 and S8, 5 |
| A silent stream is aborted and opened again | S5, 6 |
| Only keep-alives for longer than the limit | S5, 7 |

## 5. Left out

- The dashboard's groups, tabs, cards and filter button, the finished tasks on screen,
  and the household's day: E6.2.
- The nav on the Duo: E6.3. The sweep looks at this epic's screens there.
- Anything more on Admin, which has no board yet.
- Long-lived caching of the files in `assets/`. They are checked again on each load as
  now, which is right, only not the fastest.
- A change of member behind a tab whose stream is still open. The server ends that
  stream at its next keep-alive, so for up to 20 seconds the tab names the old member.
  The same is true if the change falls in the moment between `/api/me` and the stream
  of one attempt, until the next reconnect. Closing these fully needs the snapshot to
  say whose session it is, which is a server change this phase does not need.

For Dan at the gate: the page a failed sign-in lands on is still unstyled (section 2).
Is that plain enough, or should it be given the app's look by hand?

## 6. What the refuters found

| Finding | Handled |
| --- | --- |
| S5/S8: an ended session first shows as a lost connection | Taken. The server finishes the stream and only the next request gets a 401, so after a clean end the store tries again at once and calls the connection lost only if that fails with something else (section 2). A guard stops a tight loop. S4 criterion 6, S5 criteria 3 and 4, S6 criterion 4 and S8 criteria 3 and 5 follow, with the order "stream ends, then a 401" |
| S5: never asking `/api/me` again can leave the app signed in as the wrong member | Taken. Every attempt asks `/api/me` before it opens the stream, and the newest answer wins (section 2). S5 criterion 5 has the unit test with another member on reconnect, and S9 criterion 3 the name on screen. What stays open is in section 5 |
| S3: the unit test ties `tokens.css` to `STYLE.md` | Taken. The test is gone. S3's reviewer compares the starting values once, and `tokens.css` is free to move on (S3 criterion 1) |
