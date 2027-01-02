# Decisions: calcify-dxo.5, the look check on a real folding iPhone

## Accepted as is

## Deferred

## Rework agreed

- `web/STYLE.md`'s "Real devices" section is the record of what the folding iPhone does (the short window, unpainted pinned content, `100vh`, `100dvh`, the missing manifest). A comment in `Frame.module.css` gives the one reason its rule needs and points there, and does not retell the finding. (decided by triage, 2027-01-01)
- In the top bar's padding beside the clock, the factor on `env(safe-area-inset-top)` is a switch and not a measurement: it gives no room with no top inset and all of `--room-clock` with one. Its comment says so, and that the product has to exceed `--room-clock`. (decided by triage, 2027-01-01)
- The home-screen test in `web/src/main.test.tsx` sets only `standalone` on the real `navigator` and removes it afterwards. It does not replace `navigator`, because the test starts the whole app, and other code may read it. (decided by triage, 2027-01-01)

## Review-pass rules

- A test that needs one property of a browser global sets that property on the real object, and does not replace the global. (decided by triage, 2027-01-01)
- Prose in `web/STYLE.md` wraps at 80 columns. Prettier does not check this. (decided by triage, 2027-01-01)
