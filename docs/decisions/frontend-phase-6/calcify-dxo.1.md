# Decisions: calcify-dxo.1, E6.1 App frame, sign-in and live data

## Accepted as is

## Deferred

## Rework agreed

- Nothing in `web/` names `web/dist`. The build goes to `src/calcify/web/`, so `web/eslint.config.js` has no `globalIgnores(['dist'])` and `web/.prettierignore` has no `dist` line. A checkout that still holds an old `web/dist` deletes it; lint and format are not told to skip it. (decided by triage, 2027-01-01)

## Review-pass rules
