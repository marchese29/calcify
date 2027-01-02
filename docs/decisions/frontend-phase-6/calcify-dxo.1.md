# Decisions: calcify-dxo.1, E6.1 App frame, sign-in and live data

## Accepted as is

## Deferred

- Signing out has no time limit. `logout()` in `web/src/api/calls.ts` takes no signal, so `signOut()` of the live store stays pending until the browser gives up on the request. The epic plan puts the 60 second limit only on `/api/me` and the stream, and says nothing of `/auth/logout`. A limit would change what a member sees on Admin (S9, `calcify-dxo.1.9`: the button is disabled while signing out is under way, and "Signing out failed. Try again." shows only when the promise rejects), so it is a choice for the plan and not for S5. (decided by triage, 2027-01-01)

## Rework agreed

- A listener of the live store that throws does not end the stream. The store calls every state listener and announcement listener through one helper that hands what a listener throws to `reportError` and carries on. Only a failed request or a failed read of the stream counts as a lost connection. (decided by triage, 2027-01-01)
- `signOut` of the live store calls `end()` itself after a success and after a 401. It does not lean on the 401 listener of `calls.ts` having run `end()` first; `end()` does nothing the second time. (decided by triage, 2027-01-01)

- Nothing in `web/` names `web/dist`. The build goes to `src/calcify/web/`, so `web/eslint.config.js` has no `globalIgnores(['dist'])` and `web/.prettierignore` has no `dist` line. A checkout that still holds an old `web/dist` deletes it; lint and format are not told to skip it. (decided by triage, 2027-01-01)

## Review-pass rules
