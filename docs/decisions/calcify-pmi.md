# Return to the starting address after sign-in: decisions

Task: `calcify-pmi`. This file ranks below the design and the files in
`docs/decisions/phase-1/` and `docs/decisions/frontend-phase-6/`.

## Accepted as is

- The return path is checked twice in one sign-in: when `/auth/login` reads it
  from the query, and when the callback reads it from the sign-in cookie. Each
  is a read of outside input: the cookie is unsigned, so the browser can change
  it between the two. (decided by triage, 2027-01-01)

## Deferred

- "Try again" on `/sign-in-failed.html` links to a bare `/auth/login`, so a
  member whose sign-in fails once and who tries again lands on `/`, not on the
  address they started from. Keeping the address needs the failed page to know
  it: the page is a static file, so either the redirect to it carries the
  checked return path and the page builds its link from that, or the server
  renders the page. That changes what a failed sign-in shows and is outside
  this story's acceptance criteria. It matters once pages with ids in their
  address exist (front-end phase 7 on). (decided by triage, 2027-01-01)

## Rework agreed

- A checked return path has its own type, `ReturnPath`, which only
  `return_path()` in `src/calcify/api/sign_in_cookie.py` produces.
  `PendingSignIn.return_to` is a `ReturnPath` with no default, and
  `authorization_request` takes it, so a `PendingSignIn` is built whole and the
  type checker refuses one built from an unchecked string. (decided by triage,
  2027-01-01)
- `test_a_refused_callback` looks for the state, the nonce and the code
  verifier in the answer and the log, not for the return path, which is not a
  secret. (decided by triage, 2027-01-01)

## Review-pass rules

- A string becomes a redirect target only through `return_path()`. A finding
  that a caller redirects to, or stores, a return path that is a plain `str` is
  valid. (decided by triage, 2027-01-01)
