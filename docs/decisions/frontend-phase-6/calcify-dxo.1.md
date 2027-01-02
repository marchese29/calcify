# Decisions: calcify-dxo.1, E6.1 App frame, sign-in and live data

## Accepted as is

## Deferred

- After signing in, a member lands on `/`, whatever address they started from. That is the server's doing (`_start_session` in `src/calcify/api/auth.py` redirects to `/`), and S6 (`calcify-dxo.1.6`) merges with it as it is. Sign-in will return a member to the address they started from, as a server story of its own (`calcify-pmi`), to land before pages with ids in their address exist. Until then this is not a finding against any story of this epic. (decided by Dan, 2027-01-01)

- Signing out has no time limit. `logout()` in `web/src/api/calls.ts` takes no signal, so `signOut()` of the live store stays pending until the browser gives up on the request. The epic plan puts the 60 second limit only on `/api/me` and the stream, and says nothing of `/auth/logout`. A limit would change what a member sees on Admin (S9, `calcify-dxo.1.9`: the button is disabled while signing out is under way, and "Signing out failed. Try again." shows only when the promise rejects), so it is a choice for the plan and not for S5. (decided by triage, 2027-01-01)

## Rework agreed

- A listener of the live store that throws does not end the stream. The store calls every state listener and announcement listener through one helper that hands what a listener throws to `reportError` and carries on. Only a failed request or a failed read of the stream counts as a lost connection. (decided by triage, 2027-01-01)
- `signOut` of the live store calls `end()` itself after a success and after a 401. It does not lean on the 401 listener of `calls.ts` having run `end()` first; `end()` does nothing the second time. (decided by triage, 2027-01-01)

- Nothing in `web/` names `web/dist`. The build goes to `src/calcify/web/`, so `web/eslint.config.js` has no `globalIgnores(['dist'])` and `web/.prettierignore` has no `dist` line. A checkout that still holds an old `web/dist` deletes it; lint and format are not told to skip it. (decided by triage, 2027-01-01)

- The top bar of the frame states its room as `box-sizing: content-box; min-height: var(--tap-min)` in `web/src/Frame.module.css`. Its padding, the safe area and the line under it are not added up a second time in the `min-height`, so a `--tap-min` button beside the heading leaves the bar the same height on every screen. (decided by triage, 2027-01-01)
- `web/src/App.test.tsx` puts the browser's address back to `/` after each test, so every test starts at `/` whatever ran before it. (decided by triage, 2027-01-01)
- The `App` test for a lost connection starts signed in and connected, changes the store to `lost: true`, and asserts that the nav is the same element as before. That a lost connection still gives the `app` page is `viewOf`'s choice and is tested in `web/src/view.test.ts`; `App`'s own part is that the frame is not remounted. (decided by triage, 2027-01-01)
- `web/src/Frame.test.tsx` has one test for the notice: 'announces a notice that comes and goes in a status that is there all along'. It starts with no notice, shows one, and ends with none and an empty status, so it covers the no-notice case too. There is no separate test that only renders `Frame` without a notice, as nothing could break that it alone would catch. (decided by triage, 2027-01-01)

## Review-pass rules
