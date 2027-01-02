# Front-end phase 6: Duo sweep

Phase epic: `calcify-dxo`. Date: 2027-01-01.

The sweep looked at the whole phase at the four Duo sizes: 466x678, 678x466,
626x890 and 890x626. The bar was only that nothing looks dumb there. It made one
finding, which becomes one story.

## 1. Findings

| # | Finding | Seen at | Becomes |
| --- | --- | --- | --- |
| 1 | "Sign in" and "Sign out" stretch into 858px black bars | 890x626 | S1 |

**Finding 1** clears the bar on the signed-out page. The bar is the only thing there
besides the word "Calcify", and it reads as a divider more than a button. It is the
first screen a person sees on the unfolded phone. Admin has the same bar, a little
less odd because it lines up with the content. Both come from the one rule in
`web/src/Button.module.css`, `width: 100%` with no widest size, so one change fixes
both.

The screenshots at 626x890 and 678x466 show the same button at 594px and 646px. The
sweep did not report those, but the same rule changes them too.

The style file gives full-width buttons no widest size, and no board shows either
screen. Where the boards do not settle a matter of taste, the style file says to pick
something sensible and record it as a token. S1 picks 460px, the widest a sheet gets,
so a button in a sheet can still fill it.

## 2. Stories, in stack order

| Key | Story | Loop | Boards | Sizes | Duo | Browser test |
| --- | --- | --- | --- | --- | --- | --- |
| S1 | Give full-width buttons a widest size | light | None | None | No | No |

S1 is light because it is a token and the style rules that use it. No board shows
these screens, so there is none to name. The light loop has no reviewer per screen
size, so the implementer measures the sizes in the acceptance criteria in a browser.

### S1 Give full-width buttons a widest size

- Add `--width-button: 460px` to `web/src/tokens.css`, beside `--width-sheet`, and a
  row for it in the "Touch and fixed sizes" table of `web/STYLE.md`: "Widest a
  full-width button gets".
- `.button` in `web/src/Button.module.css` keeps `width: 100%` and gets that
  `max-width`.
- `.failure` in `web/src/Admin.module.css` gets the same `max-width`, so that "Signing
  out failed. Try again." stays centred under the button.
- No component changes. The signed-out page already centres its button, and on Admin
  the button starts at the left, under "Signed in as".

Acceptance:

1. Signed-out page at 890x626, 626x890 and 678x466: "Sign in" is 460px wide, 48px
   high, and centred in the window under "Calcify".
2. Admin at the same three sizes: "Sign out" is 460px wide and 48px high, and its left
   edge lines up with "Signed in as Teela".
3. Admin at 890x626 after signing out failed: "Signing out failed. Try again." is
   centred under the button, not under the whole screen.
4. At 466x678 and on the iPhone, 393x852, both screens are unchanged: each button still
   fills the width between the screen's sides, 361px on the iPhone.
5. 460px is written once in `tokens.css` for this, and the rules use the token.
   `web/STYLE.md` lists it.
6. No browser test is written or changed, and the existing unit tests pass unchanged.

## 3. For Dan at the gate

- **The widest size of a button, 460px,** is a taste call that no board settles. It is
  one token, `--width-button`, if you want another.
- **"Sign out" at the left on Admin.** S1 leaves it under "Signed in as" rather than
  centring it. Admin is a placeholder with no board, so its real layout can settle
  this later.
