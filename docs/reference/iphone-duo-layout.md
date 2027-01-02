# Laying out for the iPhone Duo

Read this before you change anything that decides where things sit on the screen:
the frame, the top bar, the nav, or a screen's outer padding.

"The Duo" is Dan's folding iPhone. A check on the real phone found faults that
plain test windows had never shown. This guide explains them. The binding rules
are in [web/STYLE.md, "Layouts"](../../web/STYLE.md#layouts). If the two ever
differ, STYLE.md wins.

Each fact is marked:

- **Measured**: seen or read off the real phone, with the app opened from the
  home screen unless it says otherwise.
- **Worked out**: follows from the measurements or the code. Nobody has measured
  it on the phone.

> **Where the code is.** The fixes came in with story `calcify-dxo.5`, on branch
> `claude/calcify-dxo.5-folding-iphone-frame`. That branch was still in review
> when this was written (2027-01-01). If you cannot find `--room-clock` in
> `web/src/tokens.css`, it has not merged into your branch yet.

## Words used here

- **Folded, open**: which screen is in use, the small outer one or the large
  inner one.
- **Upright, sideways**: taller than wide, or wider than tall. CSS calls these
  `portrait` and `landscape`.
- **Strip**: an edge the phone reserves for itself. CSS reads its size with
  `env(safe-area-inset-top)`, and the same for `right`, `bottom` and `left`.
- **Pill**: the black shape around the front camera (Apple's Dynamic Island). It
  grows to show a timer or music.
- **Rail**: the nav as a column of icons down one side.
- **Home-screen mode**: the app opened from its home-screen icon, with no Safari
  bars around it.

## The four positions

Sizes are CSS pixels, width x height. The phone draws 3 real pixels for each.

| Position         | Size (measured)                                | Strips (measured)             | Nav (worked out)     | Two columns (worked out) |
| ---------------- | ---------------------------------------------- | ----------------------------- | -------------------- | ------------------------ |
| Folded, upright  | 461x678                                        | right 84, bottom 34           | Rail, right edge     | No                       |
| Folded, sideways | 678x461                                        | left 84, bottom 34            | Rail, left edge      | Yes                      |
| Open, upright    | 669x951 true, but reported as 669x869 (see 4)  | top 82, bottom 34             | Along the bottom     | Yes                      |
| Open, sideways   | 951x669                                        | right 84, bottom 34           | Along the bottom     | Yes                      |

Strips not listed are 0. The one gap is open and upright, where only the top and
bottom strips were noted.

The last two columns come from the conditions in STYLE.md:

- Upright, 450px to under 600px wide: rail down the right edge.
- Sideways, under 550px high: rail down the left edge.
- Anything else: nav along the bottom.
- 600px wide or more: two columns, and the tabs beside the title.

## The quirks

### 1. The strips are large, and they move

- **What happens:** content at an edge is covered by the clock or camera, or cut
  by a rounded corner. (Measured)
- **Why:** the side strip is 84px wide, for the camera and clock. It is on the
  right in two positions, on the left in one, and along the top in the fourth.
  The home bar takes 34px at the bottom in all four. (Measured)
- **Rule:** never assume an edge is free, and never write 84, 82 or 34 into a
  stylesheet. Read the strip with `env(safe-area-inset-*)`. Each strip is handled
  by one element only, or its room is left twice.
- **Where:** `web/src/Frame.module.css`. `.frame` pads for the left and right
  strips, `.bar` for the top, and `.nav` or `.screen` for the bottom. The strips
  reach the page at all because of `viewport-fit=cover` in `web/index.html`.

### 2. Open and upright, the top strip is mostly empty

- **What happens:** keeping clear of the whole 82px strip leaves a blank band
  across the screen. (Measured)
- **Why:** the clock and pill are only in the top right. (Measured)
- **Rule:** the top bar sits in the strip, beside the clock, and keeps its far
  end clear by `--room-clock`.
- **Where:** `.bar` under `(orientation: portrait) and (width >= 600px)` in
  `Frame.module.css`. Its right padding is
  `calc(var(--space-8) + min(var(--room-clock), env(safe-area-inset-top) * 10))`.
  The `min()` is a switch: with no top strip, as in Safari, it comes to 0, and the
  bar keeps its usual padding.

### 3. The pill grows without notice

- **What happens:** the pill widens to show a timer, and covers the end of the
  top bar. (Measured)
- **Why:** open and upright, the clock and pill reach 136px in from the right
  edge when small, and about 198px with a timer running. (Measured) The page is
  not told. The top strip's size does not say how wide the pill is. (Worked out)
- **Rule:** use `--room-clock`, now 216px, which is 18px more than the largest
  size seen. Do not trim it to fit one more thing in the bar. At 669px wide, the
  bar has 421px left for the title, tabs and buttons. (Worked out: 669, less 216,
  less 16 of padding at each end.)
- **Where:** `--room-clock` in `web/src/tokens.css`.
- The other three positions were fine with the grown pill. (Measured)
- **Open question for Dan:** what the bar should do if the pill grows past 216px.
  Do not settle it in code without asking.

### 4. Sizes go stale after a fold or a turn

- **What happens:** in home-screen mode, the nav at the bottom was cut off after
  folding, unfolding or turning. (Measured)
- **Why:** the phone can keep reporting an old, shorter height. Open and upright
  it reported 869 when the screen was 951 high. Anything with `position: fixed`
  is not painted below the reported height. Content in the page itself is. `100vh`
  was the true height every time. (Measured) The missing 82px is the height of the
  top strip. (Worked out)
- **Rule:** in home-screen mode, nothing may be pinned to the window's bottom, and
  no script may trust `window.innerHeight`. The frame is part of the page and is
  `100vh` high. Put new bottom-edge things inside the frame.
- **Where:** `:global(html[data-home-screen]) .frame` in `Frame.module.css`, with
  `position: absolute; bottom: auto; height: 100vh`.
- **In Safari it is the other way round.** There `.frame` is `position: fixed;
  inset: 0`. The code's comment records why: on the open Duo held sideways, Safari
  gave `100dvh` as more than the part of the window it showed, which put the nav
  off the bottom. So use neither `100dvh` nor one single rule for both modes.

### 5. The usual test for home-screen mode says no

- **What happens:** `@media (display-mode: standalone)` does not match, even when
  the app is open from the home screen. `navigator.standalone` is `true`.
  (Measured)
- **Why:** the app has no web manifest, the file that describes an installable
  app.
- **Rule:** in CSS, use `html[data-home-screen]`. Do not use `display-mode`.
- **Where:** `web/src/main.tsx` sets the attribute from `navigator.standalone`
  before the app draws.
- The attribute only says how tall the frame is. Which layout applies is still
  chosen by the window's size in CSS, as STYLE.md says.

### 6. The bottom strip belongs to what scrolls

- **What happens:** with the 34px on the frame, a dead grey band shows under the
  list. (Measured)
- **Why:** padding on the frame shortens the list, so cards stop above the strip
  rather than sliding through it.
- **Rule:** beside a rail, the padding goes on the scrolling area. The list runs
  to the screen's end, and its last card can still scroll clear of the home bar.
  With the nav along the bottom, the nav takes the strip instead.
- **Where:** `.screen` in the rail block of `Frame.module.css`, and
  `.nav` for the bottom nav. `.status:not(:empty)` does the same for a notice, so
  that an empty one leaves no band.

### 7. The rail stays put, below the camera

- **What happens:** a rail that scrolls with the page is lost, and icons at its
  top end up under the camera.
- **Why:** the rail is in the same strip as the camera and clock, not beside it.
  `--width-rail` is 84px, the same as the strip. (Measured strip, token width)
- **Rule:** only `.screen` scrolls. The rail is its own grid column, and its icons
  start below the room kept for the camera.
- **Where:** `.nav` in `Frame.module.css`. The room is `--room-rail-upright`
  (240px) and `--room-rail-sideways` (136px). The column is as wide as
  `--width-rail` or the strip, whichever is larger.
- **Before you add a nav item:** four items need 254px. Sideways, with 136px above
  and 34px below, that leaves 37px of the 461. A fifth needs 66px, so the rail
  would start to scroll. (Worked out from the tokens)
- `--room-rail-sideways` and the small pill in quirk 3 are both 136px. They are
  different measurements. Do not merge them.

### 8. Safari gave grid rows the wrong height

- **What happens:** on the folded Duo held sideways, gaps showed under the cards
  in the two-column list.
- **Why:** Safari gave the rows of a CSS grid the height that a far narrower card
  would have needed. This is from the code's comment. The cause inside Safari is
  not known.
- **Rule:** lay out two columns of cards as a wrapping flex row, not a grid. This
  is about cards whose height depends on their width. The frame itself is still a
  grid.
- **Where:** `.cards` under `(width >= 600px)` in
  `web/src/Dashboard.module.css`: `flex-flow: row wrap`, with each card
  `flex: 0 0 calc((100% - var(--space-5)) / 2)`.

### Two smaller guards

Both are in `web/src/base.css`:

- `overscroll-behavior: none` on `html` and `body`, so that a drag past the end
  does not pull the whole page.
- `text-size-adjust: 100%`, so that the phone does not enlarge text when it is
  held sideways.

## Do and don't

Do:

- Read strips with `env(safe-area-inset-*)`, and give each one a single owner.
- Use only the media query conditions in STYLE.md.
- Let `.screen` do the scrolling.
- Check all four real sizes with their strips, and 393x852 for a plain iPhone.

Don't:

- Pin anything to the window's bottom with `position: fixed`.
- Use `100dvh`, or read `window.innerHeight`, to size the app.
- Use `display-mode: standalone`.
- Put anything in the last 216px of the top bar when open and upright.
- Call a layout done because it looked right in a plain window.

## What a test window can show

The test windows used so far are 466x678, 678x466, 626x890 and 890x626, with no
strips. They are close to the folded sizes and well off the open ones, and with no
strips they could not show quirks 1, 2, 3, 6 or 7.

| A test window can show                                | Only the real phone can show              |
| ----------------------------------------------------- | ----------------------------------------- |
| Which layout applies at each size                     | Stale sizes after a fold or turn          |
| Strips, if you set them (below)                       | Faults in Safari's own engine             |
| The top bar's room for the clock, once strips are set | The pill itself, small or grown           |
| The home-screen frame, if you set the attribute       | That the phone reports home-screen mode   |

Chromium can be given strips from a Playwright test. This was tried with the
repo's own Playwright, and `env()` returned the values:

```ts
await page.setViewportSize({ width: 461, height: 678 });
const session = await page.context().newCDPSession(page);
await session.send('Emulation.setSafeAreaInsetsOverride', { insets: { right: 84, bottom: 34 } });
```

To see the home-screen frame, set the attribute by hand:
`document.documentElement.dataset.homeScreen = ''`. For open and upright, use
669x951 with top 82 and bottom 34.

## Real-phone checklist

These need Dan and the phone. Do not mark them as passed from a test window. List
them for him when a change touches the frame, the bar or the nav.

Open the app from the home screen, then:

1. In each of the four positions: nothing is under the clock, the camera, the home
   bar or a rounded corner.
2. Fold, unfold and turn the phone without closing the app. After each, the nav is
   whole and reaches the screen's end.
3. Scroll the list to its end in each position. The last card clears the home bar,
   and no grey band shows under the list.
4. Scroll the list while folded. The rail does not move, and its icons are clear of
   the camera.
5. Start a timer, leave the app open and upright, and check that the top bar is
   clear of the grown pill. Try music too: only a timer has been measured.

Then open it in Safari:

6. In each position, the nav is fully in view.
7. Folded and sideways, after a turn, there are no gaps under the cards.
