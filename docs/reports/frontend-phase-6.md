# Front-end phase 6: Dashboard, at the gate

Phase epic `calcify-dxo`. Written on 2027-01-01, with main at `aed6315`.

## Summary

**The machine check passes.** Every story of the phase is merged, the Duo sweep
is done and its one story is merged, the whole browser suite passed on main
against a real seeded server (6 of 6), and each epic's browser test is on main,
follows its steps and has no fixed wait.

One thing in the machine check is a judgement you may overrule:
`web/browser-tests/dashboard-duo.spec.ts:32` wraps its layout checks in
Playwright's `expect(...).toPass({ timeout: 5_000 })`. I did not count it as a
fixed wait; the reasons are under "Machine check".

What is left is yours: the look check, five look notes, two taste calls from the
sweep and one question from the plan. They are in "Look check" at the end.

## What was built

A member signs in on a phone and sees the household's tasks, live. Nothing can
be changed yet.

| Story | Title | PR | Loop | Review |
| --- | --- | --- | --- | --- |
| `calcify-dxo.1.1` | Build the web client into the server's package | #126 | full | approved without final review |
| `calcify-dxo.1.2` | Have browsers check the index page again on every load | #127 | backend | approved |
| `calcify-dxo.1.3` | Add the style tokens, the font and the base styles | #128 | full | approved |
| `calcify-dxo.1.4` | Add typed calls to the server and a reader for its event stream | #129 | full | approved |
| `calcify-dxo.1.5` | Keep the household's live state in one store that reconnects | #130 | full | approved without final review |
| `calcify-dxo.1.6` | Open the app signed in or signed out | #131 | frontend | approved, after an escalation to Dan |
| `calcify-dxo.1.7` | Add the frame, the nav and the four screens | #132 | frontend | approved without final review |
| `calcify-dxo.1.8` | Say on screen that the connection is lost | #133 | frontend | approved without final review |
| `calcify-dxo.1.9` | Show who is signed in on Admin, and sign out | #134 | frontend | approved without final review |
| `calcify-dxo.1.10` | Browser test for app frame, sign-in and live data | #135 | light | approved |
| `calcify-pmi` | Return a member to the address they started from after sign-in (server) | #136 | backend | approved |
| `calcify-dxo.2.1` | Keep the household's day and today's finished tasks | #137 | full | approved |
| `calcify-dxo.2.2` | Show the household's open tasks in groups | #138 | frontend | approved |
| `calcify-dxo.2.3` | Show the tasks done today | #139 | frontend | approved without final review |
| `calcify-dxo.2.4` | Cut Coming up to three cards and "+N more" | #140 | frontend | approved without final review |
| `calcify-dxo.2.5` | Switch between Household and Mine | #141 | frontend | approved without final review |
| `calcify-dxo.2.6` | Browser test for the dashboard list | #142 | light | approved |
| `calcify-dxo.3.1` | Write the Duo layouts into the style file | #143 | light | approved |
| `calcify-dxo.3.2` | Run the nav down the edge of the folded Duo | #144 | frontend | approved |
| `calcify-dxo.3.3` | Put the cards in two columns and the tabs beside the title | #145 | frontend | approved |
| `calcify-dxo.3.4` | Browser test for the dashboard on the Duo | #146 | light | approved |
| `calcify-dxo.4` | Give full-width buttons a widest size (from the sweep) | #147 | light | approved |

"Approved without final review" means the story was reworked after its one
review cycle and the rework was not reviewed again. Eight stories have it. For
the six frontend ones (`1.7`, `1.8`, `1.9`, `2.3`, `2.4`, `2.5`) the screenshots
predate that rework.

In the app on main:

- **Sign-in.** Signed out, every address shows "Calcify" and "Sign in". After
  signing in, a member lands back on the address they started from
  (`calcify-pmi`). A failed sign-in shows the server's plain page.
- **Frame.** Four screens at `/`, `/chores`, `/new` and `/admin`, with a nav.
  All chores and New are placeholders. Admin says who is signed in and signs
  out.
- **Live data.** One store holds the household from the event stream and
  reconnects after 1, 2 then 5 seconds. A lost connection shows "No connection.
  Trying to reconnect…" and keeps what is on screen.
- **Dashboard.** Open tasks under Overdue, Today, Coming up and No deadline,
  and the tasks done in the household's day under Done today. Coming up is cut
  to three cards with "+N more". Household and Mine tabs; Mine shows only the
  member's own tasks.
- **Duo.** Below 600px wide on a folded Duo the nav is a rail of icons: right
  edge upright (466x678), left edge sideways (678x466). From 600px the tabs sit
  beside the title and the cards are in two columns. Full-width buttons stop at
  460px.

## Boards covered

All in `docs/wireframes/boards/`.

| Board | Size | Covered by |
| --- | --- | --- |
| `Main` | iPhone 393x852 | E6.1, E6.2 |
| `iphone-mine` | iPhone 393x852 | E6.2 |
| `duo-outer-upright` | 466x678 | E6.3, sweep |
| `duo-outer-sideways` | 678x466 | E6.3, sweep |
| `duo-inner-portrait` | 626x890 | E6.3, sweep |
| `duo-p-mine` | 626x890 | E6.3, sweep |

890x626 has no board (one comes with E7.4); it was built and swept by the rule
of the style file.

The plan settled one difference from the boards: Mine shows only the member's
own tasks, where the Mine boards differ. It is not a finding. You can turn it
round at the gate.

## Module layout

```
web/src/
  main.tsx                 starts the app
  App.tsx                  picks what the whole window shows
  view.ts                  the rule behind that choice
  OpeningPage.tsx          "Loading…" or "No connection" before the app is known
  SignedOutPage.tsx        "Calcify" and "Sign in"
  Page.module.css          layout of a page that stands alone
  Frame.tsx, .module.css   the signed-in app: screen of the address, notice, nav
  Dashboard.tsx, .module.css          groups of cards, "+N more", "Nothing to do."
  DashboardControls.tsx, .module.css  filter button and Household/Mine tabs
  dashboardView.ts         groups, order and cards for Household or Mine
  TaskCard.tsx, .module.css           one card
  Admin.tsx, .module.css   who is signed in, and Sign out
  useSignOut.ts            the state of signing out
  Button.module.css        the full-width button
  Note.module.css          the shared grey note
  tokens.css, base.css     style tokens, font and base styles
  api/
    types.ts               what the server sends
    calls.ts               typed calls to the server
    events.ts              reader for the event stream
  live/
    household.ts           applies one stream change to the household
    store.ts               the live store: reconnects, sign-out
    listeners.ts           tells listeners; a throwing one stops nothing
    day.ts                 the household's day in its timezone
    today.ts               the day and the tasks done in it, as one value
    useLiveState.ts        the store as a React hook
    useToday.ts            today as a React hook
web/browser-tests/
  fixtures.ts, today.json  signed-in members and the pinned day
  sign-in.spec.ts, household.spec.ts   from the foundation
  app-frame.spec.ts        E6.1
  dashboard-list.spec.ts   E6.2
  dashboard-duo.spec.ts    E6.3
```

The build goes to `src/calcify/web/`, which is never committed.

## Decisions

From `docs/decisions/frontend-phase-6/`. Each is **decided by triage** unless it
says otherwise.

### `calcify-dxo.1`

- Accepted, decided by triage: "Signing out failed. Try again." stays on Admin
  until Sign out is pressed again or the page reloads, also after a visit to
  another screen.
- Deferred, decided by triage: "Sign out" loses keyboard focus after a failed
  keyboard sign-out (bead `calcify-iti`).
- Deferred, **decided by Dan**: after sign-in a member lands on `/` (became the
  server story `calcify-pmi`, since merged).
- Deferred, decided by triage: signing out has no time limit (bead
  `calcify-3e1`).
- Rework agreed, decided by triage:
  - A listener that throws does not end the stream; the error goes to
    `reportError`.
  - `signOut` ends the stream itself after success and after a 401.
  - Nothing in `web/` names `web/dist`.
  - The top bar has `box-sizing: content-box; min-height: var(--tap-min)`
    (replaced by the `calcify-dxo.2` entry below).
  - `App.test.tsx` resets the address to `/`.
  - The lost-connection test asserts the nav is the same element.
  - One Frame test covers the notice.
  - Each screen's content sits in the `screens` table of `Frame.tsx`.
  - The full-width button has its own `Button.module.css`; `Page.module.css`
    holds only the standalone page's layout; no `composes` across screens.

### `calcify-dxo.2`

- Accepted, decided by triage: `TaskCard.test` does not assert style classes for
  the late label or the member's own circle.
- Accepted, decided by triage: with no open task and something done today, the
  story before Done today shows the heading only.
- Accepted, decided by triage: the room for a button beside the heading belongs
  to `.title` (`min-height: var(--tap-min)`), not to `.bar`. This replaces the
  top bar entry of `calcify-dxo.1`.
- Deferred, decided by triage: Frame takes the Dashboard's props one by one
  (bead `calcify-yrm`).
- Rework agreed, decided by triage:
  - The today store tells listeners through the shared `tell` in
    `live/listeners.ts`, and there is one `retryWait(failures)`.
  - `live/today.ts` holds household, day and finished tasks as one value,
    present or absent as a whole.
  - The module is named `dashboardView.ts`; no two names differ only by case.
  - The grey note is shared in `Note.module.css`.
  - `Card` is a union over `mark`.
  - The Coming up row carries its `limit` (`COMING_UP_CUT`).
  - The Frame prop is `onChooseWhose`; `WhoseTabs` keeps `onChoose`.
  - In the tests: the day change is tested in two halves; test data is ordered
    so that only the named rule gives the right order; groups are ones
    `dashboardOf` could give; `dueOn(uid, due)` helper in `App.test`; table rows
    carry literal expected values and spell out headings and titles; test
    households include the assignee.

### `calcify-dxo.3`

- Rework agreed, decided by triage: the top bar's row is `--tap-min` high at
  every size; from 600px the tabs' border adds no height.
- Rework agreed, decided by triage: the placement of the filter button and the
  tabs stays in `DashboardControls.module.css`.

## Escalations

One.

- **`calcify-dxo.1.6`**, reason "approach, behavior or server change": after
  sign-in a member always landed on `/`, whatever address they opened. Dan
  answered on 2027-01-01: merge as is, and fix it on the server. Bead
  `calcify-pmi`, merged as PR #136 and closed.

## Design gaps reviewers noted

- **`calcify-dxo.1.9`**: a failed sign-out is still shown after leaving Admin
  and coming back (`web/src/Frame.tsx:70-71`, `web/src/useSignOut.ts:7-12`; the
  plan's criterion 6 of that story). Triage accepted the behaviour as is; see
  the first decision of `calcify-dxo.1`.
- **`calcify-dxo.2.5`**: the recorded rule for the top bar's height no longer
  described the code (`web/src/Frame.module.css:10-25` against the "Rework
  agreed" top bar entry of `calcify-dxo.1`). The `calcify-dxo.2` decisions file
  now carries the entry that replaces it.
- From the decisions: signing out has no time limit (`calcify-3e1`), and the
  keyboard focus after a failed sign-out (`calcify-iti`).

## Server change needed

The workflow flagged two stories whose implementer's report had a "Server
change needed" section that nobody acted on:

- `calcify-dxo.1.8`
- `calcify-dxo.2.2`

**I could not find the text of either section.** It is not in PR #133 or #138,
not in the beads' notes and not in any file of the worktrees. So I cannot say
what either asked for. The implementers' reports were not kept on disk.

The nearest text on disk is in the plan of `calcify-dxo.1`, in its out-of-scope
list: a change of member behind an open tab would need the snapshot to say whose
session it is, "a server change this phase does not need". Whether that is what
either section said, I do not know.

The one server change the phase did make is `calcify-pmi` (PR #136).

## The Duo sweep

Four reviewers looked at the whole phase, one at each Duo size, with main at
`5114ece`. Plan: `docs/plans/frontend-phase-6/duo-sweep.md`.

| Size | Verdict | Findings |
| --- | --- | --- |
| Outer portrait 466x678 | approved | none |
| Outer landscape 678x466 | approved | none |
| Inner portrait 626x890 | approved | none |
| Inner landscape 890x626 | approved with comments | one, not blocking |

- **What it found:** "Sign in" and "Sign out" stretched to 858px in an 890px
  window.
- **The story that came of it:** `calcify-dxo.4`, "Give full-width buttons a
  widest size" (PR #147, light loop, approved). `--width-button: 460px` in
  `web/src/tokens.css`, a `max-width` on `.button` and on Admin's failure
  message, and a row in `web/STYLE.md`. No screenshot shows it; the light loop
  takes none.
- **Notes that did not become stories:**
  - 460px is a taste call (one token).
  - "Sign out" stays at the left on Admin and is not centred.
  - The "Signing in failed" page is unstyled at every size; the phase test asks
    for "a plain page".
  - "Needs: Filter is on order" is cut at 678x466, as the board draws it.
  - The sort and filter button is there but disabled.
- All four reviewers found the main checkout's `web/node_modules` stale (no
  `react-router`) and served a fresh build from a copy. The gate's `npm ci` put
  the checkout right.

## Deferred-finding beads

The tidy made one change: it added the label `phase:frontend-6` to
`calcify-br0`. It added no link and closed no bead.

| Bead | What it asks | From | Tidy | Why still open |
| --- | --- | --- | --- | --- |
| `calcify-3e1` | Signing out has no time limit | `calcify-dxo.1.5` | nothing; label and link were there | `logout()` in `web/src/api/calls.ts:46-48` takes no signal, and `signOut()` in `web/src/live/store.ts` sets no limit |
| `calcify-iti` | Keyboard focus drops off "Sign out" when signing out fails | `calcify-dxo.1.9` | nothing; label and link were there | `web/src/Admin.tsx:15` still disables the button while signing out |
| `calcify-yrm` | Every Frame test has to carry the Dashboard's props | `calcify-dxo.2.5` | nothing; label and link were there | `FrameProps` still takes `dashboard`, `onShowMore`, `whose` and `onChooseWhose` one by one |
| `calcify-br0` | "Try again" after a failed sign-in loses the address | `calcify-pmi` | **label `phase:frontend-6` added**; link was there | `src/calcify/web/sign-in-failed.html:11` still links a bare `/auth/login` |
| `calcify-pmi` | Return a member to the address they started from | `calcify-dxo.1.6` | nothing | closed already, by PR #136 |

`calcify-c27` was created during the phase but comes from `calcify-avp` (backend
dates). It is not of this phase and I left it alone.

## Machine check

**Passed.**

### (a) The whole browser suite, on main, against a real seeded server

`cd web && npm run test:browser` after `git pull`, `npm ci`,
`npx playwright install chromium` and `uv sync --locked`. The command starts the
stack itself: the calcify server, a CalDAV server, the test identity provider
and the seeded household, on port 8100.

**6 passed in 16.2 seconds, exit 0.**

| File | Tests | Result |
| --- | --- | --- |
| `app-frame.spec.ts` | 1 | passed |
| `dashboard-duo.spec.ts` | 1 | passed |
| `dashboard-list.spec.ts` | 1 | passed |
| `household.spec.ts` | 1 | passed |
| `sign-in.spec.ts` | 2 | passed |

The stack shut down with the command; nothing listens on 8100 and the working
tree is clean.

Seven `radicale` processes from earlier steps were already running and are not
mine, so I left them: pid 734166 (worktree `calcify-dxo.1.3`) and pids 863734,
868332, 871815, 872354, 872834 and 873062 (worktree `calcify-dxo.3.3`).

### (b) Each epic's browser test is on main and ran

| Epic | PR | File | On main | Ran in (a) |
| --- | --- | --- | --- | --- |
| `calcify-dxo.1` | #135 | `web/browser-tests/app-frame.spec.ts` | yes | yes |
| `calcify-dxo.2` | #142 | `web/browser-tests/dashboard-list.spec.ts` | yes | yes |
| `calcify-dxo.3` | #146 | `web/browser-tests/dashboard-duo.spec.ts` | yes | yes |

### (c) What each test waits on, and whether it follows its steps

No test uses `waitForTimeout`, `setTimeout`, a sleep or a hand-written retry
loop. Two lines have to do with time:

- **`web/browser-tests/dashboard-duo.spec.ts:32`**:
  `const eventually = (check) => expect(check).toPass({ timeout: 5_000 });`,
  used for the layout checks after each `setViewportSize`. **My judgement: not a
  fixed wait.** It is Playwright's own retrying assertion. It reads what the
  screen shows (the boxes of the nav, the tabs and the cards), ends as soon as
  the check holds, and fails after 5 seconds if it never does. It is there
  because a bounding box has no web-first assertion of its own. It is still a
  retry, on Playwright's intervals, so if you read "a retry loop on a delay" to
  include it, the machine check fails on this line alone.
- **`web/browser-tests/app-frame.spec.ts:76`**:
  `await expect(notice).toBeHidden({ timeout: 15_000 });`. A longer limit on a
  web-first assertion, because the app's next reconnect can be 5 seconds off.
  Not a fixed wait.

Steps:

| Test | Epic's steps | Skipped | Weaker than the step |
| --- | --- | --- | --- |
| `app-frame.spec.ts` | 9 | none | none |
| `dashboard-list.spec.ts` | 13 | none | asserts "+2 more" is there, not that it sits below the cards |
| `dashboard-duo.spec.ts` | 7 | none | at 626x890 and 393x852 it asserts each nav label is visible and that there are four, not their order |

## Look check

Dan, this part is yours.

**Open the index:**
`/home/dan/workspace/calcify/.worktrees/.shots/frontend-phase-6/index.md`

It holds:

- **10 stories**, in the order you would walk the app, with 439 screenshots.
- **86 sweep screenshots** at the four Duo sizes.
- **5 look notes.** Nothing was done about any of them.

Marks in it:

- Six stories' screenshots predate their last rework, which nobody reviewed:
  `calcify-dxo.1.7`, `1.8`, `1.9`, `2.3`, `2.4`, `2.5`.
- No story had its behaviour review skipped, and none lacks screenshots.
- No screenshot shows the 460px button of `calcify-dxo.4`.

The five look notes, each a question for you:

1. B1-F3: which background does a page that stands alone get, `--page` or
   `--paper`?
2. B1-F4: keyboard focus on the black "Sign in" button is hard to see.
3. B1-F2: the Dashboard is back at the top after a visit to another screen.
4. B2-F1: with a bottom inset, the reconnect notice floats above an empty
   strip.
5. B3-F2: ordinary words of about eleven letters break mid-word beside a due
   label at 678x466.

Also yours:

- The two taste calls of the sweep: 460px, and "Sign out" at the left.
- The plan's question: is the unstyled "Signing in failed" page plain enough?
- Mine shows only the member's own tasks, where the Mine boards differ.
- Whether `toPass` at `dashboard-duo.spec.ts:32` counts as a fixed wait.

**Anything you reject goes into the style file, `web/STYLE.md`, as a note. That
edit is yours to make.** The phase epic `calcify-dxo` stays open until you have
looked.
