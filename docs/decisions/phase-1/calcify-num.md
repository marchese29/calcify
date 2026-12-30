# Phase 1 epic: decisions

Epic: `calcify-num`. This file ranks below the design and the phase plan.

## Accepted as is

## Deferred

- The `authlib<1.10` entry in `[tool.uv] constraint-dependencies` applies to
  the whole resolution, not only the dev group. It exists because
  `oidc-provider-mock` 0.4.8 answers `POST /oauth2/authorize` with 500 on
  Authlib 1.10.0. Authlib is not a runtime dependency yet, so nothing in
  calcify is held back today. When E1.6 adds Authlib for sign-in [6.9], the
  test provider would cap calcify's own sign-in library. Before that lands,
  either the provider supports Authlib 1.10 and the constraint is removed, or
  the provider runs in its own environment so the constraint leaves the
  project's resolution. (decided by triage, 2026-12-29)

## Rework agreed

- The phase test seeds the CalDAV account in its own step that finishes before
  `running_calcify` is entered. Phase plan section 2 says "Seeded before
  calcify starts", lists are discovered at startup only (1.3), and E1.8 serves
  nothing until the first full sync has finished, so a calcify started on an
  empty account can never pass. (decided by triage, 2026-12-29)
- `IdentityProvider.authorize` raises `IdentityProviderError` when the
  provider answers 5xx. Only an answer the provider gives to calcify's own
  authorization request (a 4xx, or a redirect to the wrong place) reaches an
  assertion in `sign_in`. A provider that breaks is a broken harness and must
  fail CI rather than count as the expected failure. (decided by triage,
  2026-12-29)
- `events_within` raises `AssertionError` when the stream ends before its
  deadline. The timeout is the only normal way out, so a calcify that closes
  the stream after a batch of changes fails step 4. (decided by triage,
  2026-12-29)
- In `phase_tests/test_phase_1.py` every CalDAV write is its own statement
  whose result is bound to a name. No write happens inside the arguments of a
  call that builds an expected value. (decided by triage, 2026-12-29)
- An event read from the stream is a frozen `Event(name, data)` dataclass, not
  a two-item list. A snapshot is put in one order by a single function that
  sorts `lists` and `tasks` in the snapshot's own data; nothing sorts through
  a JSON round trip or at any depth. (decided by triage, 2026-12-29)
- `free_port` lives in `tests/support/process.py` with `answers` and
  `running_process`. Every test server uses it, and `caldav.py` holds only
  what CalDAV servers share. (decided by triage, 2026-12-29)

## Review-pass rules

- In `phase_tests` and its fixtures, an `AssertionError` is raised only for
  what calcify did. A failure of the CalDAV server, the identity provider or
  the harness raises something else, at the helper that talks to it. An
  assertion on a response that calcify did not send is a blocking finding.
  (decided by triage, 2026-12-29)
- The strict xfail hides every step after the first failing one. A change to
  the phase test's steps or helpers is checked by a reviewer against a
  stand-in for calcify, or by reading each step against plan section 2, not
  by the suite reporting xfailed. (decided by triage, 2026-12-29)
