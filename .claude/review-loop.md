# Review loop config: calcify

Read by every agent in the dans-implement-review-loop. Calcify is a Python 3.15 FastAPI service, managed with uv, with a web client in `web/` (see Frontend).

## Checks

Scoped checks, run between changes on the files touched (`<files>` is the changed Python files, `<tests>` the test files under `tests/` that cover them):

- `uv run ruff check <files>`
- `uv run ruff format --check <files>` (fix with `uv run ruff format <files>`)
- `uv run basedpyright <files>`
- `uv run pytest <tests>`

End gates, run once before the implementer reports on a first implementation:

- `uv sync --locked`
- `uv run ruff check`
- `uv run ruff format --check`
- `uv run basedpyright`
- `uv run pytest`

A rework, a CI fix or any later pass runs only the scoped checks on what it touched, plus the whole-project `uv run ruff check`, `uv run ruff format --check` and `uv run basedpyright`. It does not run the whole suite again.

Left to CI, and never run locally as a gate:

- `uv run pytest phase_tests`
- `uv run pytest --caldav-server=stalwart`
- `uv run pytest phase_tests --caldav-server=stalwart`

CI runs all three on every pull request (`test.yml`, including its `stalwart` job), and they take many minutes each on this machine. Run a single phase test or a single Stalwart test by name only when the change is to that test or you are chasing a failure CI reported in it. Say in the report which suites were left to CI; that is not a skipped gate.

A test must not assume what only Radicale does, such as the account living at `/`.

If a dependency changed, `uv lock` must have run and `uv.lock` must be in the same commit as `pyproject.toml`.

## Frontend

The web client is in `web/`: React, Vite and TypeScript, managed with npm. Everything below runs from `web/`, after `npm ci`.

A change that touches only `web/` does not run the Python checks above. A change that touches no file under `web/` does not run these.

Scoped checks (`<files>` is the changed files, `<tests>` the test files that cover them):

- `npx eslint <files>`
- `npx prettier --check <files>` (fix with `npx prettier --write <files>`)
- `npm run typecheck`
- `npm test -- <tests>`

End gates, run once before the implementer reports on a first implementation:

- `npm ci`
- `npm run lint`
- `npm run format:check`
- `npm run typecheck`
- `npm test`
- `npm run build`

A rework, a CI fix or any later pass runs only the scoped checks on what it touched, plus `npm run lint` and `npm run format:check`. It runs `npm ci` again only when `package.json` or `package-lock.json` changed, and does not run the whole suite or the build again.

`npm run build` puts the client in `src/calcify/web/` (`index.html` and `assets/`), which the server serves. The build is never committed.

`npm run dev` proxies `/api`, `/auth` and `/sign-in-failed.html` to the calcify server at `CALCIFY_SERVER_URL` (default `http://localhost:8000`).

A server with seed data: `npm run serve:browser` builds the app and starts a real calcify server that serves it, with a CalDAV server, the test identity provider, the wireframe boards' sample household (`tests/support/household.py`) and today pinned. Everything is thrown away when it stops. It needs `uv`.

- Members: Dan (the admin) and Teela. The identity provider's sign-in page has an "Authorize as dan" and an "Authorize as teela" button.
- The pinned day is in `web/browser-tests/today.json`. The server's clock starts at noon of it. The browser's clock has to be pinned too, as the client works out "today" from it: browser tests import `test` from `browser-tests/fixtures.ts`, which does that, and any other browser session calls Playwright's `page.clock.setFixedTime('<pinned day>T12:00:00-08:00')` before it loads the page.

Opening it from another device, such as a phone on the home network: `CALCIFY_BROWSER_HOST=<this machine's address> CALCIFY_BROWSER_TODAY=<the real day> npm run serve:browser`, then open `http://<that address>:8100` there.

- `CALCIFY_BROWSER_HOST` (default `127.0.0.1`) is the IPv4 address calcify and the identity provider listen on and are reached at. Because the day is pinned, the server's `[testing]` guard applies: `public_url` must be on `localhost`, a loopback address or a private network (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `fc00::/7`). Public, link-local and `0.0.0.0` addresses are refused, as are other host names.
- `CALCIFY_BROWSER_TODAY`, a date such as `2027-01-12`, replaces the day in `today.json`; unset or empty, the file's is used. A phone's clock is not pinned, so give it the real day.
- Leave both unset for the browser tests, which reach the stack at `127.0.0.1` and pin the browser to the day in `today.json`.

Signing in through the dev server: the server sends the identity provider back to its `public_url`, so that has to be the dev server's address. In two terminals:

- `CALCIFY_BROWSER_PUBLIC_URL=http://localhost:5173 npm run serve:browser`
- `CALCIFY_SERVER_URL=http://127.0.0.1:8100 npm run dev -- --strictPort`

Then open `http://localhost:5173/auth/login`. Any other server needs the same: `public_url = "http://localhost:5173"` in its config.

The wireframe boards are in `docs/wireframes/boards/`, each with a picture beside it; `docs/wireframes/README.md` says how to read them.

The style file is `web/STYLE.md`. Every screen is compared with it, and a hard-coded colour or size in a screen or component is a finding.

Browser tests use Playwright, and are in `web/browser-tests/`:

- Command: `npm run test:browser`, or `npm run test:browser -- <tests>` for named files. It needs `uv`, and once `npx playwright install chromium`.
- Starting the app for them: `npm run serve:browser`, as above. The test command starts the stack itself, and fails if the port is taken. Set `CALCIFY_BROWSER_REUSE=1` to use a stack already started with `npm run serve:browser` on the same port; a running stack serves the last build of its checkout.
- Base URL: `http://127.0.0.1:<CALCIFY_BROWSER_PORT>`, default 8100. To run several side by side, such as one per worktree, give each its own `CALCIFY_BROWSER_PORT`.

The browser suite is left to CI as a gate, like the phase tests (`browser.yml`). Run a single browser test file by name only when the change is to that test or you are chasing a failure CI reported in it.

## Commits

- Subject format: a short imperative sentence, capitalized, no prefix and no task id (for example "Add typed API stubs for every route in the design doc"). The task id goes in a `Refs: <task id>` trailer instead.
- Body: optional bullets for what changed, when the subject isn't enough.
- Required trailers, in this order, on every commit:
  - `Refs: <task id>` (leave out when the task id is `none`)
  - `Co-Authored-By: Claude <the model you run as> <noreply@anthropic.com>`
  - `AI-Attribution: All code generated by Claude with human involvement and review.`
- The beads git hooks may add their own trailers or stage `.beads/` files. Leave what they add; never hand-edit anything under `.beads/`.

## Branches

- Pattern: `claude/<task id>-<short-slug>`

## Decisions file

- Default: `docs/decisions/phase-<N>/<epic id>.md`, where `<N>` comes from a `phase:<N>` label on the bead or its parent epic, and `<epic id>` is the story's parent epic. One file per epic keeps lanes that run in parallel from editing the same file. Every agent also reads the other files in `docs/decisions/phase-<N>/` as binding. For a bead without a phase, `docs/decisions/<task id>.md`.

## Settled records

Binding, highest precedence first, all above the decisions file:

- `docs/design/2026-11-21-caldav-storage.md`: the design. A change that contradicts it is escalated, never fixed by bending the design.
- `docs/plans/phase-<N>/README.md`: the phase plan (contract and phase test), when the bead has a phase.
- `docs/plans/phase-<N>/<epic id>.md`: the epic plan, when the bead has a phase.

## Never commit

- `.env` and anything with credentials, including CalDAV server passwords used in local testing.
- `.venv/`, `.vim/`, `.ruff_cache/`, `.worktrees/`.
- `node_modules/`, `src/calcify/web/index.html`, `src/calcify/web/assets/`.

## Rubric notes

- "Drowning in NULL" means `None`: `Optional[...]` / `X | None` threaded through signatures, and `if x is None` guards deep in the call stack. Strict basedpyright forces some narrowing; a guard that exists only to satisfy it usually means the value should have been validated earlier.
- "Walking when we should be parsing" means `dict[str, Any]` and raw iCalendar or JSON traversal in business logic. Parse at the edge into Pydantic models (FastAPI request and response bodies) or dataclasses, and pass typed values inward.
- Quieting the type checker is a smell in its own right: `Any`, `cast(...)`, `# type: ignore` and `# pyright: ignore` each need a reason a reviewer would accept.
- Tests use pytest functions and fixtures; tests that reach into private attributes (`obj._thing`) are the "Leaking Abstractions" and "Test offerings" smells.

## Project rules

- Native VTODO fields first. Data with no native CalDAV or VTODO field lives in calcify's own `X-` properties, supported only in calcify's client.
- Never break third-party CalDAV clients. Round-trip properties calcify doesn't understand, unchanged.
- Don't bend a design only to surface calcify-only data in other clients.
- The design doc in `docs/design/` is the source of truth. A change that contradicts it is an escalation, not a fix.

## Tool notes

- Use `bd show <id>` to read the task's bead and its parent epic. Only the skill changes bead state.
