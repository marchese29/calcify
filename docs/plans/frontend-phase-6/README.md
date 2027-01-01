# Front-end phase 6: Dashboard

Phase epic: `calcify-dxo`. Date: 2027-01-01.

This plan covers the phase only. It names the boards, settles what the boards
and the records leave open between epics, and splits the phase test by epic.
Each epic gets its own plan in this folder when it starts. It ranks below the
[design](../../design/2026-11-21-caldav-storage.md); numbers in brackets are
design sections. The epics are in section 8.3 of the
[breakdown](../../design/2026-12-29-implementation-breakdown.md), and the way
the phase runs is in the
[workflow doc](../../design/2026-12-31-frontend-phase-workflow.md).

## 1. What the phase delivers

A member signs in on a phone and sees the household's tasks, live.

- **E6.1:** signing in and out, the nav between four screens, the style file's
  tokens, typed calls to the server, and one store fed by the event stream. It
  also puts the built client into the server itself, in place of the placeholder
  page.
- **E6.2:** the dashboard on an iPhone: Household and Mine, the groups, the task
  card, and changes appearing in place.
- **E6.3:** the same dashboard on the Duo, mainly folded.

Nothing about a task can be changed from the app yet. Ticking off, handing over,
postponing and blocking are phase 7. All chores, New and Admin are placeholders,
and so is the filter button.

## 2. Boards

All are in `docs/wireframes/boards/`, each with a picture beside it.

| Board | Path | Shows | Own Duo layout | Epic |
| --- | --- | --- | --- | --- |
| `Main` | `docs/wireframes/boards/Main.dc.html` | iPhone dashboard, Household | No | E6.1 (nav and frame), E6.2 |
| `iphone-mine` | `docs/wireframes/boards/iphone-mine.dc.html` | iPhone dashboard, Mine | No | E6.2 |
| `duo-outer-upright` | `docs/wireframes/boards/duo-outer-upright.dc.html` | 466x678: nav down the right edge, one column | Yes | E6.3 |
| `duo-outer-sideways` | `docs/wireframes/boards/duo-outer-sideways.dc.html` | 678x466: nav down the left edge, two columns, tabs beside the title | Yes | E6.3 |
| `duo-inner-portrait` | `docs/wireframes/boards/duo-inner-portrait.dc.html` | 626x890, Household: bottom nav, two columns, tabs beside the title | Yes | E6.3, and the sweep |
| `duo-p-mine` | `docs/wireframes/boards/duo-p-mine.dc.html` | 626x890, Mine: the same layout | Yes | E6.3, and the sweep |

No board is missing and none is out of place. The sheets, swipes and toast in
these files' markup are hidden on the pictures and belong to phase 7.

**The unfolded Duo upright, 626x890.** The breakdown calls its two boards "sweep
only", but they do have a layout of their own, and the workflow doc's section 5
checks the dashboard at every Duo size. So E6.3 builds that layout too: it is the
two columns of 678x466 with the iPhone's bottom nav. The sweep still looks at it.

**The unfolded Duo sideways, 890x626,** has no board here. Its layout, the list
beside a task, is E7.4. In this phase it only has to not look dumb.

## 3. Settled for the whole phase

1. **Mine shows only the member's own tasks.** The boards' Mine also lists
   unassigned tasks. The phase test agreed in the breakdown says "only theirs",
   and the style file calls the boards starting guidance, so the phase test wins.
   Unassigned tasks are under Household. The counts and "+N more" on
   `iphone-mine` and `duo-p-mine` therefore do not match the app, and that is not
   a finding. It is one filter in the client, so Dan can turn it round at the
   gate (section 6).
2. **Groups run Overdue, Today, Coming up, Done today, No deadline.** The records
   put tasks with no deadline at the bottom, and no board shows them. A group
   with nothing in it is not shown, as on the boards. Only Coming up is cut, to
   three cards and "+N more"; tapping that shows the rest in place.
3. **Done today is completed tasks only.** `GET /api/tasks/finished` also returns
   skipped ones. `since` is the start of the household's day. The client asks:
   - on every snapshot, the first one and each one after a reconnect. A task
     finished while the stream was down gives no `task.removed` [7.1], so this is
     the only way to learn of it;
   - when a task leaves the open set [6.5];
   - when the household's day changes (item 9).

   Each answer replaces the group. If a call fails, the cards already there stay
   and it is asked again. A task that is in the open set is never shown under Done
   today, whatever an earlier answer said, so one that is reopened leaves it.
4. **Sign-out is on the Admin screen,** under "Signed in as" and the member's
   name. No board places it. Every member sees the Admin item and this screen.
   The name comes from the store's members, so a rename shows live.
5. **A lost stream is said on screen.** While the store cannot reach the stream
   the frame shows a short notice that it is trying again, and the notice goes
   when a new snapshot arrives. The first retries come within a few seconds.
   What was already on screen stays.
   - **Silence is a lost stream too.** A phone that sleeps or changes network can
     leave the request open with no error and nothing more arriving. The server
     sends a keep-alive about every 20 seconds [7.1], so 60 seconds with no bytes
     at all counts as lost: the store aborts the request, the notice shows and the
     retries start. Any bytes start the 60 seconds again, keep-alives included, and
     a request still waiting for its first bytes has the same limit. When the app
     comes back to the front the store checks the limit at once, as a phone may
     have held its timers back. The browser's own `EventSource` hides keep-alives
     from the page, so the store reads the stream with `fetch`.
   - **An ended session is not a lost stream.** The server also ends the stream
     when the session ends or the member is removed, and then answers 401. A 401
     from the stream, `/api/me` or any other call stops the retries, empties the
     store and shows the signed-out page, with no notice. Any other failure is a
     lost stream and is tried again.
6. **The nav's item is "New",** whatever the boards say. Where the nav shows icons
   only, each item keeps its name for screen readers.
7. **The phone's own pill is not the card's pill.** The black shape and the note
   "Pill and status" on `duo-outer-upright` are the phone's camera and status
   area. They are not drawn; the nav leaves room for them. The due pill on a card
   has to fit the narrower column as well.
8. **Cards in a group have a fixed order,** the same after every load. The order
   in which the server sends tasks means nothing.
   - Open tasks go by due day, earliest first; then the signed-in member's own
     before everybody else's and unassigned ones; then by title, ignoring case;
     then by `uid`. Only the day counts, as a due date is a day and not a moment
     [6.4]. No deadline uses the same rule without the day.
   - Done today goes by `finished_at`, earliest first, then title, then `uid`. The
     server sends it newest first, so the client turns it round.

   For Dan, whose screen the boards draw, this gives the boards' order. Teela sees
   her own card first in Today. Starting or blocking a task does not move its
   card. Cards in two columns fill row by row, left to right.
9. **The day can change while the app is open.** "Today" is the browser's clock
   read in the household's timezone [7.1]. At the household's midnight, and when
   the app comes back to the front, it is worked out again. If it changed, the
   groups and due labels follow and the finished tasks are asked for from the new
   day's start, so yesterday's leave Done today.

E6.1's store tells the screens of each new snapshot, each task that leaves the
open set, and a 401. Items 3, 8 and 9 are otherwise E6.2's.

### The built client goes into the server

Today calcify serves `src/calcify/web/`, which holds a placeholder page. Only the
browser test stack lays the real client over it, so the phase could pass and a
running calcify would still show the placeholder. E6.1 has a packaging story for
this, in the full loop and early in its stack. Its plan picks the way; what has to
be true afterwards:

- One command, described in the README, takes a clean checkout to a calcify that
  serves the real client at `/` [7.4]. A wheel built after it holds the client too.
- `/sign-in-failed.html` still works without the client's code.
- The built files are never committed, and building leaves `git status` clean.
- The Python checks still run without Node and without a build.
- `tests/support/browser_stack.py` serves the package's own folder and its overlay
  is gone. Every browser test then shows that the packaged client works.
- The Frontend section of `.claude/review-loop.md` still says how to start the
  app, if any of that changed.

**After an upgrade a browser must not keep the old index page.** The E5.2 plan left
this to whoever puts the build here. It changes what the server answers, so it is
a small story of its own in E6.1, in the backend loop, and not part of the
packaging story. It changes `src/calcify/frontend.py` and `tests/test_frontend.py`
only, and neither story needs the other. What has to be true afterwards, checked
without a browser:

- The index page answers with `Cache-Control: no-cache` and its `ETag` at `/`, at
  `/index.html` and at a path that falls back to it, such as `/admin`.
- Asked again with that `ETag` in `If-None-Match`, each of them answers 304, with
  the same `Cache-Control`.

Putting calcify on a machine that a phone can reach is not part of the phase
(section 6).

### Browser tests share one household

The whole suite runs against one server, and some tests change what it holds.

- The suite runs one test at a time. Playwright runs test files side by side by
  default, so E6.1 sets one worker in `web/playwright.config.ts`, in a story
  before its browser test.
- A test that changes the household puts it back, even when it fails part way.
- `signIn` in `web/browser-tests/fixtures.ts` waits for a "Calcify" heading, which
  the placeholder app shows. E6.1 makes it wait for the nav instead, in the story
  that brings the nav, so the tests already there keep passing. That is a change
  to a shared helper, which the frontend loop may make. It is not a new browser
  test, which that loop may not write.
- Later epics do not get to break an earlier epic's test. E6.1's part therefore
  says nothing about what the Dashboard screen holds.

The seed gives "Feed the cat" and "Empty the dishwasher" their times from the
boards, which `tests/test_pinned_day.py` checks. The note under "Deferred" in the
foundation's decisions file that they have none is out of date.

## 4. Phase test

Each part is one Playwright test, written by the last story of its epic. All run
against a real server with the sample household, with today pinned to Tuesday,
January 12, 2027. Every step waits for what it says is seen. "Another session"
is a second signed-in browser session that calls the server's API, because the
app cannot change anything yet.

### E6.1, `calcify-dxo.1`

Screen size 393x852.

1. Open the app without being signed in. The signed-out page shows, with a "Sign in" button and no nav.
2. Open `/auth/oidc/callback`, as if coming back from a sign-in that was never started. A plain page says "Signing in failed" and offers "Try again".
3. Press "Try again", and on the identity provider's page press "Authorize as teela". The app opens with a nav along the bottom: Dashboard, All chores, New, Admin. Dashboard is marked as the current one.
4. Press All chores, then New, then Admin. Each time that screen's own heading shows and its nav item becomes the current one.
5. Reload the page on Admin. Admin is still the screen shown, and it says "Signed in as Teela".
6. In another session, Dan renames Teela to "Teela M". Without a reload, the screen changes to "Signed in as Teela M".
7. Block the browser's requests for the event stream and reload the page. The nav is there, with a notice that the app is trying to reconnect.
8. In the other session, Dan renames Teela back to "Teela", then the requests are let through again. Without another reload, the notice goes and the screen says "Signed in as Teela".
9. Press "Sign out". The signed-out page shows and the nav is gone. Reload: still the signed-out page.

### E6.2, `calcify-dxo.2`

Screen size 393x852.

1. Sign in as Dan. The Dashboard shows with Household selected, and these groups from top to bottom: "Overdue · 1", "Today · 2", "Coming up · 5", "Done today · 2", "No deadline · 1".
2. Look at Overdue. "Water the plants" shows "2d late" and an empty circle for nobody.
3. Look at Today. It lists, in this order, "Take out trash and recycling" with D, for Dan, and no due label, and "Clean the litter box" with T, for Teela, and the in-progress mark.
4. Look at Coming up. It lists, in this order, "Replace HVAC filter" with the blocked mark, "Needs: Filter is on order", "Tomorrow" and an empty circle; "Vacuum the living room" with "In 2 days" and D; "Wash the bedding" with "In 4 days" and T. Below them is "+2 more".
5. Press "+2 more". Below "Wash the bedding" appear, in this order, "Change the water filter" with "In 5 days" and "Clean the gutters" with "In 6 days", and "+2 more" is gone.
6. Look at Done today and No deadline. Done today lists, in this order, "Feed the cat" as done with "8:05 AM" and T, and "Empty the dishwasher" as done with "9:40 AM" and D. Under No deadline, "Fix the garden gate" shows T and no due label.
7. Press Mine. Only Dan's tasks are left: "Today · 1" with "Take out trash and recycling", "Coming up · 2" with "Vacuum the living room" and "Change the water filter", and "Done today · 1" with "Empty the dishwasher". There is no Overdue group, no No deadline group and no "+N more".
8. Press Household. "Overdue · 1" and "Today · 2" are back. The page is not reloaded from here to the end.
9. In another session, Teela adds the task "Mop the kitchen", due today and hers. It appears as the last card under Today, with T, and the heading becomes "Today · 3".
10. In the other session, Teela renames it "Mop the kitchen floor" and starts it. The same card, still the last one, changes to the new title and the in-progress mark, and the heading is still "Today · 3".
11. In the other session, Teela completes it. It leaves Today, which is "Today · 2" again, and shows as done, as the last card under "Done today · 3".
12. In the other session, Teela reopens it. It is back under "Today · 3", and Done today is "Done today · 2" again.
13. In the other session, Teela deletes it. The card is gone and the heading is "Today · 2".

### E6.3, `calcify-dxo.3`

Screen size 466x678 to start with. The page is not reloaded after signing in.

1. Sign in as Dan at 466x678, the folded Duo upright. The Dashboard shows with Household selected and "Overdue · 1", "Today · 2" and "Coming up · 5". The nav runs down the right edge as icons, with Dashboard marked as the current one, and there is no nav along the bottom.
2. Look at the cards. They are in one column to the left of the nav, and nothing scrolls sideways. On "Water the plants" the title, "2d late" and the empty circle all sit inside the card without overlapping.
3. Press All chores in the nav. Its heading shows, its nav item is the current one, and the nav is still down the right edge. Press Dashboard. The groups are back.
4. Turn the phone sideways, to 678x466. The nav moves to the left edge. Household and Mine sit beside the title. The cards are in two columns: "Take out trash and recycling" on the left and "Clean the litter box" on the right of the same row. "+2 more" runs across both columns. Under "Done today · 2", "Feed the cat" is on the left and "Empty the dishwasher" on the right of the same row. Nothing scrolls sideways.
5. Press Mine. "Today · 1" holds "Take out trash and recycling" alone, and under "Coming up · 2" "Vacuum the living room" and "Change the water filter" sit side by side.
6. Unfold the phone, to 626x890. The nav moves to the bottom with its labels: Dashboard, All chores, New, Admin. Mine is still selected, the cards are still in two columns, and Household and Mine are still beside the title.
7. Change to the iPhone's size, 393x852. The nav stays at the bottom with its labels, Household and Mine go under the title, and "Vacuum the living room" and "Change the water filter" are now one above the other.

### What these parts leave out

A member with no tasks at all, and a household with none, are not in the sample
household. What the page says then is checked by E6.2's unit tests and its
behaviour reviewer.

E6.1's unit tests check:

- a stream that drops after it has opened, as opposed to one that cannot be
  opened: the notice shows, and the new snapshot replaces what was held;
- a 401 from the stream after it was open, and one from `/api/me`: the signed-out
  page shows, no notice, and no more retries;
- with a clock the test sets and no waiting, a stream that stays open but goes
  silent: past the limit its request is aborted, the notice shows and the store
  connects again. A stream that carries only keep-alives for longer than the limit
  stays connected, with no notice.

E6.2's unit tests check, with a clock the test sets and no waiting:

- a task that is open in one snapshot and missing from the next, with no
  `task.removed` between them: the finished tasks are asked for again and it shows
  under Done today;
- the household's day changing while the app is open: groups, due labels and
  `since` all move to the new day;
- a finished-tasks answer that arrives after its task was reopened: the task shows
  once, in its open group;
- the order of cards down to the last tie, for each member.

## 5. Lanes and order

One epic at a time, as agreed for this phase.

| Order | Epic | Lane | Waits on | Why |
| --- | --- | --- | --- | --- |
| 1 | `calcify-dxo.1`, E6.1 App frame, sign-in and live data | shared | Nothing in this phase | Every screen needs the frame, a session, the store and the tokens |
| 2 | `calcify-dxo.2`, E6.2 Dashboard list | tasks | `calcify-dxo.1` | It fills the Dashboard screen from E6.1's store, with E6.1's tokens, and its test signs in through E6.1 |
| 3 | `calcify-dxo.3`, E6.3 Dashboard on the folded Duo | tasks | `calcify-dxo.2` | It lays out again the cards, groups and tabs that E6.2 builds. It is also next in the same lane |

E6.3 moves the nav, which is the Shared lane's. That is safe here because nothing
runs beside it.

**Loops.** The breakdown and the bead call E6.1 "full loop", but it holds screens
as well as plumbing. The workflow doc's section 4 decides story by story, and this
plan follows it:

| Epic | Work | Loop | Boards and sizes |
| --- | --- | --- | --- |
| E6.1 | Typed calls, the store, the tokens, one Playwright worker, the packaging story | full | None |
| E6.1 | The index page's `Cache-Control` (section 3) | backend | None |
| E6.1 | The frame and nav, the placeholder screens, the signed-out page, sign-in and sign-out, the reconnect notice | frontend | `Main`, iPhone only (`duo` false) |
| E6.2 | The dashboard | frontend | `Main`, `iphone-mine`, iPhone only (`duo` false) |
| E6.3 | The dashboard and nav on the Duo | frontend | The four Duo boards, iPhone and all four Duo sizes (`duo` true) |
| Each | Its browser test, last in the stack | light | None |

A story does not mix kinds. For E6.1's screens, `Main` settles the nav and
the frame; the signed-out page and Admin have no board, so the reviewer holds them
to the style file.

## 6. For Dan at the gate

- **Mine without unassigned tasks** (section 3, item 1). The boards were drawn the
  other way. Keep it, or show unassigned tasks there too?
- **No deadline below Done today** (item 2), and **sign-out on Admin** (item 4).
  Neither has a board.
- **Your own tasks first within a day** (item 8). The boards' order fits this rule
  but does not state one.
- **Using it on a real phone.** After this phase a calcify built from `main` serves
  the real client. The repo has nothing that deploys it, such as an image, and no
  bead for one. Do you want one filed?

## 7. What the refuters found

| Finding | Handled |
| --- | --- |
| No order for cards within a group | Taken. Section 3, item 8 sets one for open and for done tasks. E6.2's steps 3, 5, 6, 9, 10 and 11 check it, and E6.3's step 4 rests on it |
| Done today goes stale after a reconnect | Taken. Item 3 asks again on every snapshot, and item 9 covers the day changing. Both are in E6.2's unit tests (section 4) |
| An ended session looks like a lost stream | Taken. Item 5: a 401 leads to the signed-out page and stops the retries. It is in E6.1's unit tests |
| E6.1's loop differs between the records | Taken. Section 5 sets the loop by kind of work, following the workflow doc |
| Nothing puts the built client into the server | Taken into E6.1 as a full-loop packaging story (section 3). Deploying calcify stays outside the phase and is a question for Dan (section 6) |
| The index page's cache rule is server behaviour but sat in the full-loop packaging story | Taken. It is its own small backend-loop story in E6.1, with criteria that need no browser (sections 3 and 5). The build, wheel, overlay and README work stays in the full loop |
| A stream that goes silent without closing is never treated as lost | Taken. Section 3, item 5: 60 seconds with no bytes, keep-alives included, is a lost stream. Both cases are in E6.1's unit tests (section 4). The server does not change |
