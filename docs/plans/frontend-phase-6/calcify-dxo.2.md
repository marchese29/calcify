# E6.2 Dashboard list: epic plan

Epic: `calcify-dxo.2` (lane Tasks). Date: 2027-01-01.

After this epic a member opens the Dashboard on a phone and sees the household's
tasks in groups, or only their own, and every change appears in place. Nothing about
a task can be changed from the app yet; that is phase 7.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md) and
the [phase plan](README.md), whose section 3 is the contract. Numbers in brackets
are design sections. It is planned against `main` at `1fe6282`.

## 1. Stories

Each is stacked on the one before it. iPhone is 393x852. No story needs the Duo
sizes: neither board has a layout of its own there, and the dashboard on the Duo is
E6.3's.

| Key | Story | Loop | Boards | Sizes | Duo | Browser test |
| --- | --- | --- | --- | --- | --- | --- |
| S1 | Keep the household's day and today's finished tasks | full | None | None | No | No |
| S2 | Show the household's open tasks in groups | frontend | `Main` | iPhone | No | No |
| S3 | Show the tasks done today | frontend | `Main` | iPhone | No | No |
| S4 | Cut Coming up to three cards and "+N more" | frontend | `Main` | iPhone | No | No |
| S5 | Switch between Household and Mine | frontend | `Main`, `iphone-mine` | iPhone | No | No |
| S6 | Browser test for the dashboard list | light | None | None | No | Yes |

**S1 is in the full loop,** though the phase plan's table names only "the dashboard,
frontend" for this epic. It puts nothing on a screen: it is plumbing beside E6.1's
live store, which went through the full loop too, and a story does not mix kinds.

**There is no backend story.** The stream, `GET /api/tasks/finished`, and the calls
that the browser test's second session makes are all there.

## 2. Settled for this epic

### The day and the finished tasks (S1)

- **Where it lives.** In `web/src/live/`, started once beside the live store in
  `main.tsx`, outside React and outside the Dashboard screen. It therefore hears the
  first snapshot, and visiting another screen loses nothing and asks nothing again.
- **What it holds:** the household's day, as `YYYY-MM-DD`, and today's finished tasks,
  which are absent until the first answer. There is neither before the first snapshot,
  which brings the timezone.
- **The day's start** is the first moment of that day in the household's timezone,
  sent as `since`. The offset is worked out for that day, so a day on which the clocks
  change is right, and so is one on which midnight does not exist.
- **When the day is worked out again:** at the household's next midnight, by a timer;
  when the page becomes visible; and on every snapshot. With the clock held still, as
  in the browser tests, this must not loop.
- **When the finished tasks are asked for:** on every snapshot, on every
  `task.removed` whatever its reason, and when the day changes.
- **Only the newest request counts.** An answer to an older one is dropped, even if it
  arrives last.
- **A failed request** is made again after 1, 2 and then every 5 seconds, as the
  stream is. What is held stays. One of the three reasons above asks at once and
  starts the count again.
- **No time limit of its own.** A request can hang when a phone changes network, but
  then the stream is lost too, and its next snapshot asks again.
- **Skipped tasks are left out.** So are those finished before the day's start: when
  the day changes, yesterday's go at once, even if the new request fails.
- **The open set wins for good.** A finished task that is in the open set is taken out
  of what is held, both when an answer arrives and when the task opens. It is not only
  hidden: otherwise a task that is completed, reopened and then deleted would come
  back under Done today until the next answer.
- **Signed out,** nothing is held, no timer or retry is left, and a late answer is
  ignored.

### Groups, order and labels (S2, S3)

- **A due day** is the date itself when `due` is a date. When it is a time, it is that
  moment's day in the household's timezone. A plain date is never read through the
  browser's own timezone.
- **Groups and their order:** Overdue, Today, Coming up, Done today, No deadline. The
  tasks of all lists are taken together. A group with nothing in it is not shown.
- **Headings** are "Overdue · 1": the name, a middle dot and the count. They are
  second level headings, in capitals by CSS only. The count is of the whole group,
  also when Coming up is cut. Each group is a list with its heading as its name.
- **Order** is the phase plan's item 8. Titles are compared with one fixed locale, so
  it does not depend on the phone's language. Two lists can hold the same `uid`, so
  the list's id comes last.
- **Due labels:** "1d late", "2d late", nothing for today, "Tomorrow", "In 2 days".
  Late is the dark pill; the others are plain text. No deadline and Done today have
  none.
- **Done cards** show the time of `finished_at` in the household's timezone, as
  "8:05 AM", in place of the due label.

### The card (S2, S3)

- From left to right: the state's mark, the title with any "Needs:" line under it, the
  due label or time, and who has it.
- **Marks** are the four drawings on `Main`, named "To do", "In progress", "Blocked"
  and "Done" for screen readers.
- **Who has it** is a circle with the first letter of the member's name as a capital:
  `--ink` for the signed-in member and `--fill-person` for anybody else, named
  "Assigned to Dan". Nobody is the dashed empty circle, named "Unassigned".
- **A member who was removed** leaves their id on the task. Such a task is drawn as
  unassigned, as nobody in the household has it.
- **"Needs: …"** shows on a blocked task that has a reason. It is one line, cut with an
  ellipsis as on `Main`. A blocked task without a reason has only the mark.
- **A long title wraps.** It is never cut, and a word with no spaces breaks.
- **Nothing on a card can be pressed.** The boards' buttons on the title and the
  circle, and the swipes, are phase 7. Their absence is not a finding.

### The top bar and the whole page (S2, S4, S5)

- **Tabs** are two buttons, Household and Mine, in a group named "Whose chores", with
  `aria-pressed` on the chosen one. The app opens on Household.
- **Mine** is the tasks whose assignee is the signed-in member, done ones included
  (phase plan, section 3, item 1). The unassigned tasks on `iphone-mine`, and its
  counts, are not copied.
- **The chosen tab and an opened Coming up last** until the page is reloaded, also
  after a visit to another screen. Opening Coming up opens it under both tabs, as on
  the board. Nothing closes it again.
- **The filter button** is drawn where `Main` has it and is named "Sort and group". It
  does nothing in this phase, so it is disabled and dimmed with `--opacity-disabled`.
  That it looks fainter than on the board is not a finding.
- **Sizes.** `Main`'s picture shows "+2 more" squeezed to half its height and the tab
  labels in 16px. Both are slips of the drawing. "+N more" is `--tap-min` high, and it
  and the tabs are in `--text-control`, as the style file says.
- **Loading:** before the first snapshot the screen says "Loading…". The same shows
  while nothing is open and the first finished tasks have not arrived, so that the
  empty text never flashes up.
- **Empty:** with no group to show, Household says "Nothing to do." and Mine says
  "Nothing of yours to do."
- **Failed:** a lost stream shows E6.1's notice, and the cards stay. A failed request
  for finished tasks says nothing on screen and is made again, as the phase plan
  settles.

## 3. The stories

### S1 Keep the household's day and today's finished tasks

Loop full. No boards, no screen sizes.

The day and the finished tasks as settled in section 2, built on the live store's
state and announcements and on `getFinishedTasks`, with a React hook to read them.
Nothing on a screen uses them yet.

Files: `web/src/live/`, with the day's arithmetic in a module of its own that S2 and S3
use too; `web/src/api/calls.ts` only if the call needs a signal.

Acceptance, by unit test, with a clock the test sets, stand-ins for the live store and
`fetch`, and no waiting:

1. The day is the household's, not the browser's: with the two in different timezones
   and the clock between their midnights, the household's wins.
2. The day's start is right on an ordinary day, on both days on which the clocks
   change, and in a timezone where midnight is skipped that day. `since` is that
   moment.
3. Nothing is asked before the first snapshot. Every snapshot asks once, and so does
   every `task.removed`, for each of its three reasons.
4. A task is open in one snapshot and missing from the next, with no `task.removed`
   between them: the finished tasks are asked for again and it is among them.
5. At the household's midnight the day moves on, the finished tasks are asked for with
   the new `since`, and yesterday's are gone at once, also when that request fails. The
   same happens when timers were held back and the page becomes visible after
   midnight. Becoming visible on the same day asks nothing.
6. With `Date.now()` standing still while timers run, the midnight timer does not loop
   and the day stays as it is.
7. Skipped tasks are left out.
8. An answer that arrives after its task was reopened does not hold that task. A held
   task that is reopened and then deleted does not come back, before or after the next
   answer. One that is reopened and completed again comes back with its new time.
9. Of two requests under way, only the newer one's answer is taken, in either order of
   arrival.
10. A failed request keeps what was held and is made again after 1, 2, 5 and 5 seconds.
    A new snapshot or removal while waiting asks at once, and no second retry is left
    running.
11. On signing out nothing is held, no more requests are made however far the clock
    moves, and an answer still on its way is ignored.

### S2 Show the household's open tasks in groups

Loop frontend. Board `Main`. iPhone only.

The Dashboard shows the open tasks in Overdue, Today, Coming up and No deadline, as
cards, in place of its placeholder. Coming up shows all its cards until S4. Done today
is S3, and the tabs and filter button are S5; their absence is not a finding here.

Files: new dashboard components beside `web/src/Frame.tsx`, which gets what the screen
needs through `App.tsx` and `view.ts`; `main.tsx`; `tokens.css` for any new token.

Flows: open the app on the Dashboard; scroll; go to another screen and back; watch
changes made in another session.

Acceptance:

1. Signed in as Dan with the seed data, the groups are, from top to bottom,
   "Overdue · 1", "Today · 2", "Coming up · 5" and "No deadline · 1". The cards, marks,
   labels, "Needs:" line and circles are those of the phase test's steps 2 to 6, as far
   as they concern open tasks.
2. Signed in as Teela, "Clean the litter box" comes first in Today, and her circles are
   the dark ones.
3. Unit tests cover the order down to the last tie for each member: due day, own tasks
   first, title ignoring case, `uid`, then list. They show that the order the server
   sends does not matter, that two tasks due the same day at different times are not
   ordered by time, and that a changed state moves nothing.
4. Unit tests cover a due time near midnight that falls on another day in the browser's
   timezone, and every label of section 2, "1d late" included.
5. **Live:** when another session adds, renames, starts, blocks, hands over, postpones
   or deletes a task, the card appears, changes, moves or goes without a reload, and
   the counts follow. A changed card that stays in its place is the same element as
   before, and the list does not jump. A renamed member's circles follow.
6. With a clock the test sets, the household's day changes: groups and labels move to
   the new day without a reload.
7. **Loading:** with the stream blocked before the first snapshot, the screen says
   "Loading…" under its heading, and no group and no empty text shows.
8. **Empty:** with no open task and the finished tasks known, and none of them done
   today, it says "Nothing to do." A group with nothing in it is not shown. The text
   does not flash up while the finished tasks are still unknown.
9. **Failed:** when the stream is lost after the cards are there, they stay, with the
   notice. A new snapshot replaces them.
10. A blocked task without a reason has no "Needs:" line. A long reason is cut with an
    ellipsis. A long title, with or without spaces, wraps inside its card and overlaps
    nothing. A task whose assignee is no longer a member shows the empty circle.
11. Cards, spacing and type match `Main` and the style file. Every colour and size is a
    token. Nothing scrolls sideways at 393x852, and the last card scrolls clear of the
    nav.

### S3 Show the tasks done today

Loop frontend. Board `Main`; its picture cuts this group off, so use the board file.
iPhone only.

The Done today group, between Coming up and No deadline, from what S1 holds.

Flows: look at what was done today; watch a task be completed, reopened, skipped and
deleted in another session; have the request for finished tasks fail.

Acceptance:

1. With the seed data, "Done today · 2" lists "Feed the cat" with the done mark,
   "8:05 AM" and T, then "Empty the dishwasher" with the done mark, "9:40 AM" and D.
   The cards are faded by `--opacity-done`. It sits above "No deadline · 1".
2. Unit tests cover the order: `finished_at`, earliest first, then title, then `uid`,
   then list, whatever order the answer has. A member's own do not come first here.
3. Times are the household's, also when the browser is in another timezone.
4. **Live:** a task completed in another session leaves its group and appears in Done
   today at its place by time, without a reload, and both counts follow. Reopened, it
   is back in its group and gone from Done today, and it is never in both. Deleted
   after that, it shows nowhere, not even briefly.
5. A task skipped in another session goes and does not appear under Done today.
6. With a clock the test sets, the household's day changes: yesterday's cards leave
   Done today without a reload, and a task done after midnight shows.
7. **Loading:** until the first answer the open groups show without waiting for it, and
   there is no Done today group.
8. **Empty:** with nothing done today the group is not shown. With nothing open and
   something done, only Done today shows, without "Nothing to do."
9. **Failed:** with `/api/tasks/finished` blocked, the open groups work as before and
   the done cards already there stay. Once it is let through, the group is brought up
   to date within a few seconds, without a reload.
10. A finished task shows no due label and no "Needs:" line, whatever it had while open.
11. Every colour and size is a token.

### S4 Cut Coming up to three cards and "+N more"

Loop frontend. Board `Main`. iPhone only.

Flows: press "+N more"; go to another screen and back; watch Coming up grow and shrink
from another session.

Acceptance:

1. With the seed data, "Coming up · 5" shows "Replace HVAC filter", "Vacuum the living
   room" and "Wash the bedding", and below them a dashed button "+2 more".
2. Pressing it shows "Change the water filter" with "In 5 days" and D, and "Clean the
   gutters" with "In 6 days" and an empty circle, below the three. The button is gone,
   the heading still says 5, and the page does not jump.
3. With three tasks or fewer there is no button; with four it says "+1 more". No other
   group is ever cut.
4. **Live:** while it is cut, a task added in another session takes its place by the
   order, and N follows. When tasks leave until three are left, the button goes. Once
   it has been opened, new tasks show without pressing again.
5. It stays open after a visit to another screen. A reload cuts it again.
6. **Loading and empty:** there is no button before the first snapshot or when nothing
   is coming up. **Failed:** the button works while the connection is lost.
7. The button is as wide as the cards, at least `--tap-min` high, and drawn from
   tokens.

### S5 Switch between Household and Mine

Loop frontend. Boards `Main` and `iphone-mine`. iPhone only.

The two tabs under the heading, and the filter button beside it, as settled in
section 2.

Flows: press Mine and Household; go to another screen and back on Mine; watch a task be
handed over in another session; open Mine with nothing in it.

Acceptance:

1. Household is chosen when the app opens. The tabs, the filter button and the line
   under them look as on `Main` and `iphone-mine`, apart from what section 2 settles.
   They stay put while the groups scroll.
2. Signed in as Dan, Mine shows only "Today · 1", "Coming up · 2" and "Done today · 1",
   with the cards of the phase test's step 7. Nothing unassigned is there, and no
   "+N more". Household brings everything back.
3. Signed in as Teela, Mine shows hers: "Today · 1", "Coming up · 1", "Done today · 1"
   and "No deadline · 1".
4. Counts, the cut at three and "+N more" go by what the chosen tab shows. Coming up
   opened under one tab is open under the other.
5. **Live:** on Mine, a task handed to the member in another session appears, and one
   handed to somebody else or to nobody goes, without a reload. If a reconnect finds
   another member signed in, Mine is that member's.
6. The chosen tab stays after a visit to another screen. A reload goes back to
   Household.
7. **Loading:** before the first snapshot the tabs are there and can be pressed, over
   "Loading…". **Empty:** with nothing of the member's to show, Mine says "Nothing of
   yours to do." **Failed:** the tabs work while the connection is lost.
8. The chosen tab, and only that one, has `aria-pressed="true"`. Each is at least
   `--tap-min` high.
9. The filter button is named "Sort and group", is `--tap-min` each way, and is
   disabled. No other screen has it or the tabs, and the heading sits at the same
   height on every screen.
10. Every colour and size is a token.

### S6 Browser test for the dashboard list

Loop light. No boards, no Duo sizes. This is the epic's browser test.

A test-only PR: one new file, `web/browser-tests/dashboard-list.spec.ts`, with one test
that walks the epic's part of the phase test against the real server with seed data. No
other file changes.

Acceptance. Screen size 393x852. The steps are the phase plan's; the words in brackets
make a step more exact.

1. Sign in as Dan. The Dashboard shows with Household selected, and these groups from
   top to bottom: "Overdue · 1", "Today · 2", "Coming up · 5", "Done today · 2", "No
   deadline · 1". [S5: selected is `aria-pressed`. S2: these are all the second level
   headings there are.]
2. Look at Overdue. "Water the plants" shows "2d late" and an empty circle for nobody.
   [S2: the circle is named "Unassigned".]
3. Look at Today. It lists, in this order, "Take out trash and recycling" with D, for
   Dan, and no due label, and "Clean the litter box" with T, for Teela, and the
   in-progress mark. [S2: the circles are named "Assigned to Dan" and "Assigned to
   Teela", and the mark "In progress". No due label means that the card's whole text is
   its title and initial.]
4. Look at Coming up. It lists, in this order, "Replace HVAC filter" with the blocked
   mark, "Needs: Filter is on order", "Tomorrow" and an empty circle; "Vacuum the living
   room" with "In 2 days" and D; "Wash the bedding" with "In 4 days" and T. Below them
   is "+2 more". [S2: the mark is named "Blocked". S4: "+2 more" is a button, and these
   three are the only cards.]
5. Press "+2 more". Below "Wash the bedding" appear, in this order, "Change the water
   filter" with "In 5 days" and "Clean the gutters" with "In 6 days", and "+2 more" is
   gone.
6. Look at Done today and No deadline. Done today lists, in this order, "Feed the cat"
   as done with "8:05 AM" and T, and "Empty the dishwasher" as done with "9:40 AM" and
   D. Under No deadline, "Fix the garden gate" shows T and no due label. [S3: as done is
   the mark named "Done".]
7. Press Mine. Only Dan's tasks are left: "Today · 1" with "Take out trash and
   recycling", "Coming up · 2" with "Vacuum the living room" and "Change the water
   filter", and "Done today · 1" with "Empty the dishwasher". There is no Overdue group,
   no No deadline group and no "+N more".
8. Press Household. "Overdue · 1" and "Today · 2" are back. The page is not reloaded
   from here to the end.
9. In another session, Teela adds the task "Mop the kitchen", due today and hers. It
   appears as the last card under Today, with T, and the heading becomes "Today · 3". [A
   second browser context signed in as Teela calls `POST /api/lists/house/tasks`, with
   the pinned day as `due`.]
10. In the other session, Teela renames it "Mop the kitchen floor" and starts it. The
    same card, still the last one, changes to the new title and the in-progress mark,
    and the heading is still "Today · 3". [`PATCH` with the ETag of the last answer as
    `If-Match`. Today has three cards, and the old title is on none of them. That it is
    the same element is S2's unit test.]
11. In the other session, Teela completes it. It leaves Today, which is "Today · 2"
    again, and shows as done, as the last card under "Done today · 3".
12. In the other session, Teela reopens it. It is back under "Today · 3", and Done today
    is "Done today · 2" again.
13. In the other session, Teela deletes it. The card is gone and the heading is
    "Today · 2". [It is not under Done today either, which still says 2.]

Also:

- The test waits only on what the screen shows, never on a timer or a sleep: no
  `waitForTimeout`, no `setTimeout` and no loop on a delay. A limit on how long an
  expectation may take is not a wait.
- It never reloads or opens an address after signing in.
- The added task is gone afterwards, even when the test fails part way. The server
  deletes only open tasks, so one that is completed at that point is reopened first.
- It passes when run by name against the seeded stack, twice in a row against the same
  one. The whole suite passes in CI.

## 4. The phase plan's unit tests for this epic

| Phase plan, section 4 | Story |
| --- | --- |
| Open in one snapshot and missing from the next: asked for again, and under Done today | S1, 4; on screen S3, 4 |
| The day changes while the app is open: groups, labels and `since` | `since` S1, 5; groups and labels S2, 6; Done today S3, 6 |
| A finished-tasks answer after its task was reopened: shown once, in its open group | S1, 8; on screen S3, 4 |
| The order of cards down to the last tie, for each member | Open tasks S2, 3; done tasks S3, 2 |
| A member with no tasks, and a household with none | S5, 7 and S2, 8 |

## 5. Left out

- Everything that changes a task, and opening one: phase 7.
- The dashboard on the Duo: E6.3.
- **A finished task that changes with no event.** The stream says nothing when another
  client deletes a completed task, edits it, or adds one that is already completed
  [7.1]. Done today catches up at the next request. That is the contract's limit.
- **Keyboard focus after "+N more"** goes with the button, as with the disabled buttons
  deferred in `docs/decisions/frontend-phase-6/calcify-dxo.1.md`. Tapping is not
  affected, and one rule for all such buttons is still to be chosen.
- `web/browser-tests/household.spec.ts` has a comment saying that the app shows no tasks
  yet, which S2 makes untrue. The test still passes, and no story here may change a
  browser test. It can go with a later clean-up.

For Dan at the gate, besides the phase plan's list:

- The filter button is there but disabled and faint. Keep it so, or leave it out until
  it does something?
- The empty texts: "Nothing to do." and "Nothing of yours to do."
