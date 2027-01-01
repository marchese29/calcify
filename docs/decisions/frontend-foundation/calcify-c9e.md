# Decisions: calcify-c9e, front-end foundation: project scaffolding

## Accepted as is

## Deferred

## Rework agreed

- The Frontend section of `.claude/review-loop.md` says what a rework runs, as the Python section does: the scoped checks plus `npm run lint` and `npm run format:check`, with `npm ci` again only when `package.json` or `package-lock.json` changed, and no second run of the whole suite or the build. Every later front-end story reads that section, and the Python rework rule names only Python commands. (decided by triage, 2026-12-31)
- TypeScript is held on 6.0 with a tilde range in `web/package.json` because typescript-eslint 8's peer range is `>=4.8.4 <6.1.0`. The commit body says so. The hold lifts when typescript-eslint supports TypeScript 7. (decided by triage, 2026-12-31)
- Signing in through the Vite dev server is not settled by this epic. The server builds the OIDC redirect URI from `public_url`, so with `public_url` on the server's own port the callback lands there and not on the dev server. The Frontend section lists it under "Still to come", and the story that writes how to start the server and the app settles it. (decided by triage, 2026-12-31)

## Review-pass rules

- A dependency in `web/package.json` that is behind its latest stable version is a finding only when nothing records why. A recorded hold, such as the TypeScript one above, is not raised again. (decided by triage, 2026-12-31)
