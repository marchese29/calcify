# Decisions: calcify-c9e, front-end foundation: project scaffolding

## Accepted as is

## Deferred

## Rework agreed

- The Frontend section of `.claude/review-loop.md` says what a rework runs, as the Python section does: the scoped checks plus `npm run lint` and `npm run format:check`, with `npm ci` again only when `package.json` or `package-lock.json` changed, and no second run of the whole suite or the build. Every later front-end story reads that section, and the Python rework rule names only Python commands. (decided by triage, 2026-12-31)
- TypeScript is held on 6.0 with a tilde range in `web/package.json` because typescript-eslint 8's peer range is `>=4.8.4 <6.1.0`. The commit body says so. The hold lifts when typescript-eslint supports TypeScript 7. (decided by triage, 2026-12-31)
- Signing in through the Vite dev server is not settled by this epic. The server builds the OIDC redirect URI from `public_url`, so with `public_url` on the server's own port the callback lands there and not on the dev server. The Frontend section lists it under "Still to come", and the story that writes how to start the server and the app settles it. (decided by triage, 2026-12-31)
- The browser test stack's port comes from one environment variable, `CALCIFY_BROWSER_PORT` (default 8100), read by both `web/playwright.config.ts` and `tests/support/browser_stack.py`. The test command starts its own stack and fails when the port is taken; it uses a stack that is already running only when `CALCIFY_BROWSER_REUSE=1` is set. Front-end phases run up to 5 stories at once in separate worktrees, and a fixed port with reuse on by default lets one worktree's run pass or fail against another worktree's build. The Frontend section of `.claude/review-loop.md` says how to run several side by side. (decided by triage, 2027-01-01)
- The browser test stack serves the server's own `src/calcify/web` folder with `web/dist` laid over it, so `/sign-in-failed.html` answers with the failed sign-in page and not the app's index page. Design 7.4 wants that page, and the E6.1 browser tests cover it. The overlay lives in `tests/support/browser_stack.py` and goes when the build is put in `src/calcify/web`, which no story tracks yet (E5.2 plan, section 4). (decided by triage, 2027-01-01)
- `write_config` lives in `tests/support`, and `phase_tests` imports it from there. Two suites use it, and `tests/support` does not import from `phase_tests`: the dependency runs one way. (decided by triage, 2027-01-01)
- The browser suite keeps a Playwright trace for a failed test, and `browser.yml` uploads `web/test-results` when the job fails. The suite is a CI-only gate, and CI failures are fixed from what the run leaves behind. (decided by triage, 2027-01-01)

## Review-pass rules

- A dependency in `web/package.json` that is behind its latest stable version is a finding only when nothing records why. A recorded hold, such as the TypeScript one above, is not raised again. (decided by triage, 2026-12-31)
