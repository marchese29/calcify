# E6.3 Dashboard on the folded Duo: epic plan

Epic: `calcify-dxo.3` (lane Tasks). Date: 2027-01-01.

After this epic the app fits the Duo. Folded, the nav runs down the edge where the
phone's camera is. On the wider sizes the cards are in two columns, with Household and
Mine beside the title. What the app shows and does is the same as before.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md) and
the [phase plan](README.md), whose section 3 is the contract. It is planned against
`main` at `b1e9517`.

## 1. Stories

Each is stacked on the one before it. "All five" is the iPhone at 393x852, and the
Duo at 466x678, 678x466, 626x890 and 890x626.

| Key | Story | Loop | Boards | Sizes | Duo | Browser test |
| --- | --- | --- | --- | --- | --- | --- |
| S1 | Write the Duo layouts into the style file | light | None | None | No | No |
| S2 | Run the nav down the edge of the folded Duo | frontend | `duo-outer-upright`, `duo-outer-sideways` | All five | Yes | No |
| S3 | Put the cards in two columns and the tabs beside the title | frontend | `duo-outer-sideways`, `duo-inner-portrait`, `duo-p-mine` | All five | Yes | No |
| S4 | Browser test for the dashboard on the Duo | light | None | None | No | Yes |

**There is no backend story.** The epic changes where things sit, and nothing else.

**S1 comes first** because the style file calls a fixed width in a component a finding,
and a media query cannot read a token. Without the rule, S2 and S3 would each be held up
by it. It is a style file edit, so it is in the light loop.

## 2. Settled for this epic

### Which layout shows when (S1)

The window's size decides, not the kind of phone.

| Layout | When | Of the checked sizes |
| --- | --- | --- |
| Nav down the right edge | Upright, 450px to under 600px wide | 466x678 |
| Nav down the left edge | Sideways, under 550px high | 678x466 |
| Nav along the bottom | Everything else | 393x852, 626x890, 890x626 |
| Two columns, tabs beside the title | 600px wide or more, wherever the nav is | 678x466, 626x890, 890x626 |

- The widest iPhone upright is 440px, so it keeps the bottom nav. An iPhone held
  sideways gets the left rail and two columns. No board shows that and nothing checks it.
- **The unfolded Duo sideways, 890x626,** has the same layout as 626x890 until E7.4 puts
  a task beside the list. The bar there is that it does not look dumb. That it differs
  from `duo-inner-landscape` is not a finding.

### How it is done (S2, S3)

- **By CSS alone.** No script reads the window's size and nothing is rendered twice.
  When the phone turns or unfolds, every element stays the one it was, so the chosen
  tab, an opened Coming up, the address and the keyboard focus all last.
- **Unit tests do not see any of it,** as jsdom lays nothing out. The tests already there
  keep passing, and a new one is written only for a change in what is rendered, such as
  the nav items' names. A test that looks for a class name or reads a stylesheet is not
  wanted. The layout is checked in the running app and by S4.
- **New tokens** go into `web/src/tokens.css`: the rail's width 84px, the room left at the
  top of the rail 240px upright and 64px sideways, and the tabs' width beside the title
  220px.

### The rail (S2)

- It is `--rail`, as high as the window, with the four items at the top in the nav's
  order, `--size-nav` each way and `--space-5` apart. The current one has a `--paper`
  square behind it and the heavier icon.
- **The camera and the note** on `duo-outer-upright` and the black circle on
  `duo-outer-sideways` are not drawn. The room for them is left empty.
- **Names.** Each link has its label as `aria-label`, and the printed label is not
  displayed in the rail. "New" is "New", whatever the boards say.
- **Safe areas.** The rail's colour reaches the window's edge, and the rail takes the
  inset of its own edge. The content takes the inset of the other edge, so neither leaves
  room twice. At the top the rail leaves the token's room or the top inset with a little
  space, whichever is more.
- **A window too short for the four items** scrolls the rail by itself. None of the five
  sizes needs it.
- **The reconnect notice** sits at the bottom of the content, beside the rail, and never
  over or under it.
- **Every screen has it,** not only the Dashboard. The signed-out and opening pages have
  no frame and do not change.

### Columns and the top bar (S3)

- Each group has its own two equal columns, `--space-5` apart, filled row by row from the
  left. A group with one card, or an odd last one, leaves the right half empty.
- **Cards keep their own height** and line up at the top of their row, as "Replace HVAC
  filter" and "Vacuum the living room" do on the boards.
- "+N more" runs across both columns. Coming up is still cut at three.
- The top bar is one row: title, tabs, and the filter button at the far right.
- Only the Dashboard has any of this. The other screens stay one column.

### Where the boards are not followed to the pixel

None of these is a finding:

- Screen sides stay 16px, as the style file says. The boards have 12px and 14px at the
  folded sizes. So a title can wrap a word earlier or later than on a board.
- The square behind the current item has `--radius-card`, where the boards have 14px.
- The tab labels are `--text-control`, as E6.2 settled.
- The filter button is faint and disabled, and Mine has no unassigned tasks, so the
  groups and counts on `duo-p-mine` do not match (phase plan, section 3, item 1).
- No deadline is there and is on no board.

## 3. The stories

### S1 Write the Duo layouts into the style file

Loop light. No boards, no screen sizes.

One file changes, `web/STYLE.md`: a short section "Layouts" with the table of section 2.

Acceptance, by reading the file:

1. It has the four layouts with their exact conditions, and each of the five checked sizes
   falls in the nav and column layout that section 2 gives it.
2. It says that a media query's condition is the one place where a size is written out
   rather than named, because a media query cannot read a token, and that a stylesheet
   uses only the conditions in this section. The Tokens section, which calls a hard-coded
   size a finding, points to it.
3. It says that the layout is chosen in CSS and never by script.
4. It says that the camera shapes and the note on the folded boards are the phone, not the
   app, and that the rail leaves room for them.
5. `npm run format:check` passes. No other file changes.

### S2 Run the nav down the edge of the folded Duo

Loop frontend. Boards `duo-outer-upright` and `duo-outer-sideways`. iPhone and all four
Duo sizes.

The nav as a rail, on every screen, as settled in section 2. At 678x466 the cards are
still one column and the tabs still under the title; that is S3 and not a finding here.

Files: `web/src/Frame.tsx`, `web/src/Frame.module.css`, `web/src/tokens.css`; the card's
stylesheet only if criterion 4 needs it.

Flows: sign in folded; go to each of the four screens; scroll the list; turn the phone,
unfold it and fold it again on any screen; lose the connection and get it back; sign out
from Admin.

Acceptance:

1. **466x678:** the nav is a rail down the right edge, from top to bottom, and there is
   none along the bottom. It shows four icons and no labels, with room left above them as
   on `duo-outer-upright`. The current item has the white square.
2. **678x466:** the same down the left edge, as on `duo-outer-sideways`. All four items are
   in view.
3. **393x852, 626x890 and 890x626:** the nav is along the bottom with its labels, as before
   this story.
4. At 466x678 the cards are in one column beside the rail. On "Water the plants" the title,
   "2d late" and the empty circle sit inside the card and do not overlap. The same holds
   for "Replace HVAC filter" with "Tomorrow" and its "Needs:" line, for a done card's time,
   and for a task added in another session with a long title and a due day far off, or long
   past.
5. Pressing each item shows that screen and marks the item as current, at every size. Each
   target is at least `--tap-min` each way.
6. A screen reader and a unit test find the links by the names "Dashboard", "All chores",
   "New" and "Admin", and the current one has `aria-current="page"`.
7. Turning or unfolding the phone moves the nav without a reload: the screen, the chosen
   tab, an opened Coming up and the focused element stay.
8. Only the list scrolls. The top bar and the rail stay put, the last card scrolls clear of
   the window's bottom, and nothing scrolls sideways at any of the five sizes.
9. With safe area insets set on each edge in turn, the rail's colour still reaches its
   edge, and no icon, card or heading lies under an inset.
10. **Loading:** with the stream blocked before the first snapshot, "Loading…" shows beside
    the rail, and the rail works. **Empty:** "Nothing to do." and "Nothing of yours to do."
    show beside it in the same place. **Failed:** with the stream lost, the notice is at the
    bottom of the content, beside the rail and covering nothing, and goes when the stream is
    back. "Signing out failed. Try again." on Admin is not covered either.
11. Every colour and size is a token, and the only conditions are the style file's.

### S3 Put the cards in two columns and the tabs beside the title

Loop frontend. Boards `duo-outer-sideways`, `duo-inner-portrait` and `duo-p-mine`. iPhone
and all four Duo sizes.

The Dashboard at 600px wide or more, as settled in section 2.

Files: `web/src/Dashboard.module.css`, `web/src/DashboardControls.module.css`,
`web/src/Frame.module.css` and `web/src/Frame.tsx` for the top bar, `web/src/tokens.css`;
the card's stylesheet only if criterion 5 needs it.

Flows: look at both tabs; press "+2 more"; scroll; turn, unfold and fold the phone on
either tab; watch tasks change in another session.

Acceptance:

1. **678x466, 626x890 and 890x626,** signed in as Dan on Household: in Today, "Take out
   trash and recycling" is on the left and "Clean the litter box" on the right of the same
   row. In Coming up, "Replace HVAC filter" and "Vacuum the living room" share a row and
   "Wash the bedding" is below on the left. In Done today, "Feed the cat" is on the left and
   "Empty the dishwasher" on the right. "Water the plants" is alone on the left and as wide
   as any other card.
2. "+2 more" runs from the left edge of the left column to the right edge of the right one.
   Pressing it puts "Change the water filter" to the right of "Wash the bedding" and "Clean
   the gutters" on the left of the next row.
3. On Mine, "Take out trash and recycling" is alone under "Today · 1", and "Vacuum the living
   room" and "Change the water filter" are side by side under "Coming up · 2".
4. Household and Mine are on the title's row, next to it, and the filter button is at the far
   right. At **393x852 and 466x678** the tabs are under the title and as wide as the content,
   and the cards are in one column, as before this story.
5. In the narrowest column, at 678x466, every title, due label or time, and circle sits
   inside its card without overlapping. The seed's titles break only between words. A long
   "Needs:" line ends in an ellipsis. A title with a very long word breaks inside its card,
   beside a label such as "12d late" too.
6. Cards in a row line up at the top, and each has its own height.
7. Turning, unfolding or folding the phone changes the layout without a reload. The chosen
   tab, an opened Coming up and the focused element stay.
8. **Live:** a task added, renamed, completed or deleted in another session appears, changes,
   moves or goes, and the cards after it fill the gap row by row. Nothing is left overlapping
   or out of order.
9. **Loading:** "Loading…" shows under the one-row top bar, and the tabs can be pressed.
   **Empty:** "Nothing to do." and "Nothing of yours to do." show in the same place.
   **Failed:** with the stream lost, the notice shows as in S2 and the cards stay in their
   columns.
10. All chores, New and Admin are as S2 left them, and the heading sits at the same height
    on every screen of one size.
11. Nothing scrolls sideways at any of the five sizes. Every colour and size is a token, and
    the only conditions are the style file's.

### S4 Browser test for the dashboard on the Duo

Loop light. No boards, no Duo sizes. This is the epic's browser test.

A test-only PR: one new file, `web/browser-tests/dashboard-duo.spec.ts`, with one test that
walks the epic's part of the phase test against the real server with seed data. No other
file changes.

Acceptance. Screen size 466x678 to start with, set for this file only. The page is not
reloaded after signing in. The steps are the phase plan's; the words in brackets make a step
more exact.

1. Sign in as Dan at 466x678, the folded Duo upright. The Dashboard shows with Household
   selected and "Overdue · 1", "Today · 2" and "Coming up · 5". The nav runs down the right
   edge as icons, with Dashboard marked as the current one, and there is no nav along the
   bottom. [Selected is `aria-pressed`, and current is `aria-current="page"`. S2: the one nav
   there is touches the window's right, top and bottom edges and not its left, its links have
   their names, and their printed labels are hidden.]
2. Look at the cards. They are in one column to the left of the nav, and nothing scrolls
   sideways. On "Water the plants" the title, "2d late" and the empty circle all sit inside
   the card without overlapping. [One column: all cards have the same left edge, each is below
   the one before, and their right edges are left of the nav. Nothing scrolls sideways:
   neither the page nor the list is wider inside than it is. The circle is named
   "Unassigned".]
3. Press All chores in the nav. Its heading shows, its nav item is the current one, and the
   nav is still down the right edge. Press Dashboard. The groups are back.
4. Turn the phone sideways, to 678x466. The nav moves to the left edge. Household and Mine
   sit beside the title. The cards are in two columns: "Take out trash and recycling" on the
   left and "Clean the litter box" on the right of the same row. "+2 more" runs across both
   columns. Under "Done today · 2", "Feed the cat" is on the left and "Empty the dishwasher" on
   the right of the same row. Nothing scrolls sideways. [Beside the title: to its right, and
   overlapping it in height. S3: cards of one row have the same top edge. "+2 more" starts at
   the left card's left edge and ends at the right card's right edge.]
5. Press Mine. "Today · 1" holds "Take out trash and recycling" alone, and under "Coming up ·
   2" "Vacuum the living room" and "Change the water filter" sit side by side.
6. Unfold the phone, to 626x890. The nav moves to the bottom with its labels: Dashboard, All
   chores, New, Admin. Mine is still selected, the cards are still in two columns, and
   Household and Mine are still beside the title. [The labels are visible. Two columns: the
   two cards of "Coming up · 2" are still side by side.]
7. Change to the iPhone's size, 393x852. The nav stays at the bottom with its labels,
   Household and Mine go under the title, and "Vacuum the living room" and "Change the water
   filter" are now one above the other.

Also:

- The test waits only on what the screen shows, never on a timer or a sleep: no
  `waitForTimeout`, no `setTimeout` and no loop on a delay. After a change of size it waits for
  the nav or the cards to be where the step says, with Playwright's own retrying expectations.
  A limit on how long an expectation may take is not a wait.
- Places are compared with each other and with the window's edges, to within a pixel. No
  position, width or token's value is written into the test.
- It never reloads or opens an address after signing in, and it changes nothing in the
  household.
- It passes when run by name against the seeded stack. The whole suite passes in CI.

## 4. Left out

- The list beside a task at 890x626: E7.4. All chores beside a chore: E7.7.
- Anything on a card that can be pressed, and the sheets, swipes and toast in the board
  files: phase 7.
- **Where Tab goes in the one-row top bar.** The filter button comes before the tabs in the
  page, and after them on the screen. It is disabled in this phase, so nobody can reach it.
  The story that makes it work settles the order.
- A layout for a computer's wide window. It gets the bottom nav and two wide columns.

For Dan at the gate, besides the phase plan's list:

- An iPhone held sideways gets the left rail and two columns, because its window is like the
  folded Duo's. No board shows it. Is that what you want?
