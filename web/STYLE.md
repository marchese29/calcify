# Style

The rules every screen is compared with. The wireframe boards in
`docs/wireframes/boards/` are the starting guidance, not a finished look. Where
they do not settle a matter of taste, pick something sensible and record it as a
token. At the phase 6 look check Dan approved the black and white look. Theming
is left for later.

## Tokens

- Every colour, type size, spacing step, radius and touch size is a named token,
  defined in one place: CSS custom properties in `web/src/tokens.css`.
- A hard-coded colour or size in a screen or component is a review finding. That
  includes borders, icon sizes and fixed widths. `0`, percentages, `fr`, `auto`
  and flex factors are not sizes. A media query's condition is the one
  exception: see [Layouts](#layouts).
- The values below are where the tokens start, and shades and sizes that the
  boards draw nearly alike are merged. Once `tokens.css` exists it holds the
  current values, and new tokens go there.

## Colour

| Token            | Value             | Use                                                          |
| ---------------- | ----------------- | ------------------------------------------------------------ |
| `--ink`          | `#111`            | Text, icons, filled buttons, strong borders, your own avatar |
| `--ink-muted`    | `#444`            | Secondary text, section labels, the unassigned ring          |
| `--ink-faint`    | `#777`            | Placeholder text                                             |
| `--paper`        | `#fff`            | Cards, sheets, nav, forms, detail pages, text on `--ink`     |
| `--page`         | `#ececec`         | Background behind a list of cards                            |
| `--panel`        | `#f2f2f2`         | Inset panel inside a form or sheet                           |
| `--rail`         | `#d4d4d4`         | Side nav on the folded Duo                                   |
| `--line`         | `#bbb`            | Card and row borders, dividers                               |
| `--line-control` | `#888`            | Borders of buttons, inputs and dashed "+N more"              |
| `--fill-person`  | `#d6d6d6`         | Another person's avatar                                      |
| `--fill-swipe`   | `#bdbdbd`         | Behind a card swiped left                                    |
| `--scrim`        | `rgba(0,0,0,0.4)` | Behind a sheet                                               |
| `--opacity-done` | `0.45`            | A done card                                                  |

## Type

Font: Inter, then `system-ui, sans-serif`. Weights: 400, 600 (card titles,
primary buttons) and 700 (headings, current nav item).

| Token            | Size | Use                                             |
| ---------------- | ---- | ----------------------------------------------- |
| `--text-nav`     | 10px | Nav labels                                      |
| `--text-caption` | 11px | Labels inside a card, such as "Due"             |
| `--text-small`   | 12px | Section labels, card notes, due pill            |
| `--text-hint`    | 13px | Sheet eyebrow, hints, avatar initial            |
| `--text-control` | 14px | Segmented control, toast, history rows          |
| `--text-body`    | 15px | Body text, buttons, sheet options               |
| `--text-title`   | 16px | Card titles, top bar title                      |
| `--text-sheet`   | 18px | Sheet title                                     |
| `--text-glyph`   | 20px | Stepper signs and small stepper numbers         |
| `--text-page`    | 22px | Screen title                                    |
| `--text-detail`  | 26px | Task or chore title on its own page, name field |
| `--text-number`  | 44px | The large stepper number                        |

Line height: `--leading-heading` 1.2, `--leading-title` 1.3, `--leading-body`
1.5. Section labels and captions are uppercase by CSS, with `--tracking-label`
0.06em.

## Spacing

`--space-1` to `--space-11`: 2, 4, 6, 8, 10, 12, 14, 16, 20, 24, 28px.

Screen sides 16px; between cards 10px; between sheet options 8px.

## Radius, borders, shadow

| Token              | Value | Use                                  |
| ------------------ | ----- | ------------------------------------ |
| `--radius-small`   | 8px   | Day cells, button inside a toast     |
| `--radius-control` | 10px  | Buttons, inputs, sheet options       |
| `--radius-card`    | 12px  | Cards, panels, toast, main action    |
| `--radius-sheet`   | 16px  | Top corners of a sheet, person tiles |
| `--radius-pill`    | 999px | Pills, chips, Save                   |

Circles are 50%. `--border` 1px, `--border-ring` 1.5px (avatar and choice
rings), `--border-strong` 2px (selected, and the name field's underline). No
shadows, except a `--border` ring in `--ink` around a selected choice.

## Touch and fixed sizes

| Token               | Value | Use                                            |
| ------------------- | ----- | ---------------------------------------------- |
| `--tap-min`         | 44px  | Smallest target: icon buttons, links, segments |
| `--size-button`     | 48px  | Full-width buttons, sheet options              |
| `--size-row`        | 52px  | Person rows, the task view's main action       |
| `--size-nav`        | 56px  | Nav items, large stepper buttons               |
| `--size-card`       | 60px  | Smallest card                                  |
| `--size-choice`     | 76px  | "Just once" and "Repeats"                      |
| `--size-tile`       | 96px  | Person tile                                    |
| `--size-avatar`     | 32px  | Avatar, inside a `--tap-min` target            |
| `--size-icon`       | 24px  | Nav and task state icons                       |
| `--size-icon-small` | 20px  | Icons inside a button or row                   |
| `--size-day`        | 36px  | Height of a day-of-month cell                  |
| `--width-sheet`     | 460px | Widest a sheet gets                            |
| `--width-button`    | 460px | Widest a full-width button gets                |

Anything tappable is at least `--tap-min` each way, even when it is drawn
smaller. The one exception is the day-of-month grid.

## Layouts

The window's size decides the layout, not the kind of phone. CSS chooses it,
never a script.

| Layout                             | When                                    | Of the checked sizes      |
| ---------------------------------- | --------------------------------------- | ------------------------- |
| Nav down the right edge            | Upright, 450px to under 600px wide      | 466x678                   |
| Nav down the left edge             | Sideways, under 550px high              | 678x466                   |
| Nav along the bottom               | Everything else                         | 393x852, 626x890, 890x626 |
| Two columns, tabs beside the title | 600px wide or more, wherever the nav is | 678x466, 626x890, 890x626 |

A media query's condition is the one place where a size is written out rather
than named, because a media query cannot read a token. A stylesheet uses only
the conditions in this section.

Two conditions choose no layout and only set the top bar's room:

| Condition                                      | What the bar does                                                       |
| ---------------------------------------------- | ----------------------------------------------------------------------- |
| `(orientation: portrait) and (width >= 600px)` | Its heading sits beside the open phone's clock                          |
| `(orientation: landscape)`                     | Keeps its own room from the top, as nothing of the device's is above it |

## Real devices

The checked sizes are test windows. A real folding iPhone (the Duo) also reserves
strips of the screen, and Safari behaves differently on it.

### Home screen

Opened from the home screen, the app has the whole screen, under the clock too
(the meta tags in `web/index.html`). The iPhone does not match
`display-mode: standalone` for an app with no manifest, so `web/src/main.tsx`
reads `navigator.standalone` and marks the page with `data-home-screen` on
`<html>`.

The frame is pinned to the window, except on a marked page, where it is part of
the page and `100vh` tall. The iPhone at times reports a window shorter than the
screen and does not paint pinned content below that height. `100vh` is the true
screen height in every state. Do not use `100dvh` for the frame: Safari on the
open phone held sideways gives more than the part of the window it shows.

### Reserved strips

The frame keeps clear of the strips with `env(safe-area-inset-*)`. The nav rail
is as wide as the wider of `--width-rail` and the strip at its edge.

| Token                  | Value | Use                                                    |
| ---------------------- | ----- | ------------------------------------------------------ |
| `--room-rail-sideways` | 136px | Left empty above the rail's items, folded and sideways |

### The top strip

Put nothing tappable in the top strip. Opened from the home screen on the open
phone held upright, the phone delivers no taps inside it. Only the screen's title
sits there, beside the clock. What a screen puts beside the title takes its own
row, which starts under the strip. With no top strip, as in Safari, the bar is
one row.

The clock's pill grows without notice (a timer, music) and pushes the clock
inward: with a timer running, open and upright, the clock reached 198px from the
right edge. `browser-tests/duo-strips.spec.ts` checks that nothing tappable is
within 198px of the right edge in the top strip. The other three positions were
fine with the grown pill.

### Measured on the Duo

From the home screen, at a device pixel ratio of 3. Strips are in px.

| Position         | Window  | Top | Right | Bottom | Left |
| ---------------- | ------- | --- | ----- | ------ | ---- |
| Folded, upright  | 461x678 | 0   | 84    | 34     | 0    |
| Folded, sideways | 678x461 | 0   | 0     | 34     | 84   |
| Open, sideways   | 951x669 | 0   | 84    | 34     | 0    |
| Open, upright    | 669x869 | 82  | 0     | 34     | 0    |

Open and upright, 869 is the height reported: `100vh` is 951, the true height.

After a fold or turn the phone can report a stale, shorter window: 951x587 open
and sideways, and 461x596 folded and upright, with a top strip of 82 and the
clock drawn across the top.

### Safari and grids

Safari gave a grid of cards wrong row heights after a fold or turn, which left
gaps under the rows. The Dashboard's two columns are therefore a wrapping flex
row. Do not lay cards out with a grid.

### In the browser tests

`browser-tests/fixtures.ts` names each position of the table above in `duo`,
with open and upright at its true 951. `holdDuo(page, duo.foldedUpright)` gives
the window that size and those strips. Call it once the page is up, as a later
navigation or change of size may drop them. `test.use({ homeScreen: true })`
sets `navigator.standalone` before the page loads. `duo-strips.spec.ts` checks
the frame in every position.

The strips are Chromium's own override of `env(safe-area-inset-*)`
(`Emulation.setSafeAreaInsetsOverride`), chosen over tokens a test would set:
the stylesheets stay as they are, and the tests read them as the phone does.

`duo.openUprightShort` is the short window: 869 reported, and `100vh` 951
(`Emulation.setSmallViewportHeightDifferenceOverride`). Pinned content ends at
869 there, but the test browser draws the page as usual. It cannot leave pinned
content unpainted below 869, or report the stale sizes seen after a fold or
turn. It also runs none of Safari's engine, so its grid faults and its `100dvh`
do not show. Those are left to the check on the device.

### Check on the device

With the app open, fold and turn the phone into each of the four positions, once
in Safari and once from the home screen. In each, look at:

- the nav: all of it is on the screen and it reaches the screen's end, also just
  after a fold or turn, which no test can show;
- the top bar: nothing of it is under the clock, and every control takes a tap;
- the bottom strip: the nav and the last card keep clear of it.

Before you change a layout, read
[Laying out for the iPhone Duo](../docs/reference/iphone-duo-layout.md).

## Wording

- Plain, short, and about the household: "What does it need?", "Nobody picked:
  anyone can take it."
- Sentence case for titles, buttons and labels.
- A **chore** comes back; a **task** is one thing to do, from a chore or one-off.
- Buttons say what happens: "Mark blocked", "Unblock and start", "Do one now",
  "Skip this one". A sheet closes with "Cancel".
- The nav is "Dashboard", "All chores", "New", "Admin". Boards that say "New
  chore" in the nav are out of date.
- Due labels: "2d late", "Tomorrow", "In 5 days", nothing for today.
- Dates: "Sun, Jan 3"; "Jan 3" in history and "last done" lines.
- A card says "Needs: …" when blocked. With no one on it, a task is
  "Unassigned"; in "Who's doing it?" your own row is "Me".

## Reading the boards

The phone outline, the 54px gap at the top, the 24px under the nav and the
dashed line across the Duo are the drawing, not the app. Use the device's safe
areas instead (see [Real devices](#real-devices)). The camera shapes and the
note on the folded boards are the phone, not the app; the nav down the edge
leaves room for them. Names and chores are sample data.
