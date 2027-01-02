# Front-end phase 6 report: Dashboard

Date: 2027-01-01. Phase epic: `calcify-dxo`. Main at `7af81f1` when the gate ran.

**The gate does not pass.** This is a partial report. The phase stopped at
`calcify-dxo.1.6`, which was escalated. Five of the ten stories of E6.1 are
merged; E6.2 and E6.3 have not started, and the Duo sweep did not run.

## Summary

- Merged: `calcify-dxo.1.1` to `calcify-dxo.1.5`, in pull requests #126 to #130.
- Escalated: `calcify-dxo.1.6`. Its code is reviewed and on a local branch, not
  on main.
- Not started: `calcify-dxo.1.7` to `calcify-dxo.1.10`, which stack on 1.6, and
  the epics `calcify-dxo.2` and `calcify-dxo.3`, which wait on E6.1 and have no
  plan or stories yet.
- The browser suite on main passes, 2 of 2 tests, but none of the phase's three
  browser tests exists, so the machine check fails.
- No child epic was closed. `calcify-dxo` stays open.

## What was built

All of it is the groundwork of E6.1. Nothing a member can see has reached main:
the app there is still only the heading "Calcify".

| Story | What it did | PR | Loop | Review |
| --- | --- | --- | --- | --- |
| `calcify-dxo.1.1` | `npm run build` puts the client in `src/calcify/web/`, and the server serves it in place of the placeholder page | #126 | full | approved without final review |
| `calcify-dxo.1.2` | The server tells browsers to check the index page again on every load | #127 | backend | approved |
| `calcify-dxo.1.3` | The style file's tokens, the Inter font and the base styles | #128 | full | approved |
| `calcify-dxo.1.4` | Typed calls to the server, and a reader for its event stream | #129 | full | approved |
| `calcify-dxo.1.5` | One store that holds the household's live state and reconnects | #130 | full | approved without final review |

`calcify-dxo.1.6`, "Open the app signed in or signed out", is built and unit
tested in the worktree `.worktrees/calcify-dxo.1.6`, on the branch
`claude/calcify-dxo.1.6-signed-in-or-out` (`feae80d`, `9c89f6b`, `3c3cb34`). The
branch is not pushed and has no pull request. Its code, test and behaviour
reviews all approved in cycle 1.

## Boards covered

None yet. The phase plan names six boards (`Main`, `iphone-mine`,
`duo-outer-upright`, `duo-outer-sideways`, `duo-inner-portrait`, `duo-p-mine`).
The merged stories have no board. `calcify-dxo.1.6` is the first story that
names `Main`, and the pages it adds (signed out, loading, failed) have no board
and are held to `web/STYLE.md`.

## How the front end's modules are laid out now

On main:

```
web/
  src/
    main.tsx              starts React, and loads the font, the tokens and the base styles
    App.tsx               the app: only the heading "Calcify" so far
    tokens.css            the style file's colours, sizes and spacing as CSS variables
    base.css              the page's own styles: background, font, margins
    api/
      types.ts            what the server sends, written by hand to match its schemas
      calls.ts            one typed function for each server route the client uses
      events.ts           reads the event stream from the bytes of a fetch response
    live/
      household.ts        applies one change event to the household's state
      store.ts            the live store: asks who is signed in, opens the stream, reconnects, signs out
      useLiveState.ts     the React hook that reads the store
  browser-tests/
    fixtures.ts           pins the browser's day and signs in as a member
    today.json            the pinned day
    sign-in.spec.ts       a member signs in (from the foundation)
    household.spec.ts     a seeded task is two days late (from the foundation)
src/calcify/web/          where the build goes; the server serves it; never committed
```

Unit tests sit beside what they test (`App.test.tsx`, `api/calls.test.ts`,
`api/events.test.ts`, `live/store.test.ts`). Nothing reads the store yet:
`main.tsx` does not start it until `calcify-dxo.1.6` merges.

## Decisions

Recorded in `docs/decisions/frontend-phase-6/calcify-dxo.1.md`:

- A listener of the live store that throws does not end the stream. What it
  throws goes to `reportError`, and only a failed request or a failed read of
  the stream counts as a lost connection. (decided by triage)
- `signOut` of the live store calls `end()` itself after a success and after a
  401, and does not lean on the 401 listener of `calls.ts` having run first.
  (decided by triage)
- Nothing in `web/` names `web/dist`: the build goes to `src/calcify/web/`, so
  lint and format have no entry for `dist`. (decided by triage)
- Deferred: signing out has no time limit; it is a choice for the plan and not
  for `calcify-dxo.1.5`. Bead `calcify-3e1`. (decided by triage)

One more is recorded only on the unmerged branch of `calcify-dxo.1.6`
(`3c3cb34`), and is marked there as decided by Dan, not by triage: after
sign-in a member lands on `/` for now, and that is not a finding against any
story of this epic.

## Escalations

- **`calcify-dxo.1.6`: approach, behavior or server change.** The behaviour
  reviewer signed in from `/admin` and came back on `/`. That is the server's
  doing, already on main: the sign-in callback always redirects to `/`. The
  records do not say which address a member returns to, and changing it needs
  the server, so triage did not decide it. The bead's notes say Dan answered on
  2027-01-01: merge the story as it is, and returning to the starting address is
  the server story `calcify-pmi`. The gate did not act on that: the story is
  still in progress, unmerged, with one agreed fix to make (`role="status"` on
  the opening page's message). A re-run of the phase picks it up.

## Design gaps reviewers noted

- `calcify-dxo.1.5`: signing out has no time limit (`web/src/live/store.ts`,
  `signOut`; `web/src/api/calls.ts`, `logout`). On a dead connection the "Sign
  out" button of `calcify-dxo.1.9` could stay disabled with no message for as
  long as the browser waits. Bead `calcify-3e1`; decide it before or with
  `calcify-dxo.1.9`.

## Server change needed

- From `calcify-dxo.1.6`: return a member to the address they started from
  after sign-in. `/auth/login` takes a return path, checks it is a path on this
  origin, keeps it in the sign-in cookie, and the callback redirects there; the
  client sends the current path. Bead `calcify-pmi`, to land before pages with
  ids in their address exist (front-end phase 7 on).

## The Duo sweep

It did not run: some units stopped, so the phase is not all on main. It found
nothing, no story came of it and it left no notes.

## Deferred-finding beads

| Bead | What it is | From | What the tidy changed |
| --- | --- | --- | --- |
| `calcify-3e1` | Design gap: signing out has no time limit | `calcify-dxo.1.5` | Nothing. It had the label and the link. Left open: `logout()` on main still takes no signal, and no later story has merged. |
| `calcify-pmi` | Return a member to the address they started from after sign-in | `calcify-dxo.1.6` | Added the `phase:frontend-6` label. It had the link. Left open: it is a server story nobody has started. |

No other open bead made during the phase names one of its stories or files.

## Machine check

**It fails.**

- a. The whole browser suite, run on main with `cd web && npm run test:browser`
  against the real stack with seed data that the command starts: 2 of 2 tests
  pass (`household.spec.ts`, `sign-in.spec.ts`). Both are from the foundation.
  The stack stopped with the run.
- b. No epic of the phase has its browser test merged. `calcify-dxo.1`: its test
  is the story `calcify-dxo.1.10`, not started. `calcify-dxo.2` and
  `calcify-dxo.3`: no story and no pull request. No file under
  `web/browser-tests/` was added by the phase.
- c. There is no phase test file to read, so nothing was checked for fixed
  waits or against the epics' steps. Every step of all three epics is
  uncovered.

## Look check

The index of the screenshot packs is at
`/home/dan/workspace/calcify/.worktrees/.shots/frontend-phase-6/index.md`.

It holds one story with screenshots, `calcify-dxo.1.6` at iPhone 393x852 (12
screenshots, all from cycle 1), and lists the three frontend stories of E6.1
that have none because they did not start. It holds two look notes, both from
`calcify-dxo.1.6`: which background a page that stands alone gets, and how hard
keyboard focus is to see on the black "Sign in" button. Nothing was done about
either. There are no sweep screenshots.

Anything you reject goes into the style file, `web/STYLE.md`, as a note. That
edit is yours to make.
