# E1.6 OIDC sign-in: decisions

Epic: `calcify-num.6`. This file ranks below the design, the phase plan and
the epic plan.

## Accepted as is

- The 40-character limit on a member id applies to the part made from the
  claims. The `-2`, `-3` suffix for a taken id is added after the cut, so a
  numbered id can be up to a few characters longer. The epic plan lists the
  limit before the suffix, nothing in the repo sizes anything by 40, and
  shortening the base to make room would give two members with one long
  username ids that differ in more than the number. (decided by triage,
  2026-12-29)

## Deferred

- When `preferred_username` is not blank but nothing of it survives as an id
  (`@example.com`, or a username with no Latin letters or digits), the id is
  `member` even if `name` would give a readable one. The epic plan says "the
  part of `preferred_username` before any `@`, or else from `name`" and does
  not say whether a part that comes to nothing falls through to `name`; the
  code takes the literal reading, where only a blank username does. Trying
  `name` next is a few lines in `base_member_id` in
  `src/calcify/db/identity.py` and one more row in the claims table in
  `tests/db/test_database.py`, but it changes which id is stored for such a
  member, and ids are permanent and written onto tasks, so it needs a line in
  the epic plan first. It only affects members created after the change.
  (decided by triage, 2026-12-29)

## Rework agreed

- Each migration step reads `PRAGMA user_version` again inside its own
  transaction and does nothing if the step is already applied, so the check
  and the change are atomic when two connections open one file together. A
  database that is already up to date, or newer than the code, still starts
  no transaction. A test opens one new file from several threads with a list
  whose second step inserts a row, and finds one row and no failure.
  (decided by triage, 2026-12-29)
- `Identity` turns a blank `name` or `preferred_username` into `None` when it
  is built. Code that reads those fields trusts them and does not check for
  blanks again. (decided by triage, 2026-12-29)
- The constant for the 40-character limit is named for what it limits, the
  base of the id: `_MAX_BASE_ID_LENGTH`. (decided by triage, 2026-12-29)
- The `clock` fixture is defined once, in `tests/conftest.py`, and serves
  every test under `tests/`. A test file does not define its own copy, so a
  change to the shared clock reaches the database tests too. (decided by
  triage, 2026-12-29)
- Tests of the routes sign in their member through one function, `sign_in` in
  `tests/support/api.py`, which returns the session token. The `signed_in`
  fixture and the session tests both call it, and a test that only needs a
  client with a live session takes `signed_in`. (decided by triage,
  2026-12-29)
- `fetch_identity` returns only an identity the database can store. Its last
  step, named `claims` in the log, refuses a `sub` that is blank or not a
  string, and refuses a `sub`, `name` or `preferred_username` that does not
  encode as UTF-8 (an unpaired surrogate from a JSON escape). Both are answers
  the protocol does not promise, so they are 400 like the provider's other
  faults, and the sign-in fails instead of minting a permanent member from a
  half-read identity. `sub` is a member's permanent key, and a provider that
  sent a blank one for everybody would put the household into one account.
  (decided by triage, 2026-12-29)
- The `error` value in the sign-in log is written only when it has the shape
  of an OAuth error code, `[a-z_]{1,64}`. Any other value is logged as
  `unrecognised`. The epic plan asks for the code and forbids the provider's
  own text, and a provider can put prose, or the authorization code, in
  `error`; the shape check is how both rules hold. It covers the callback's
  `error` query parameter and an `OAuthError` from Authlib alike, and lives in
  `SignInError`. (decided by triage, 2026-12-29)
- `SignInError` takes an error code directly, so `calcify.api.auth` does not
  import Authlib and builds no exception that is never raised. Authlib stays
  inside `calcify.api.provider`. (decided by triage, 2026-12-29)
- `PendingSignIn.parse` refuses a cookie with an empty part. An empty nonce
  would make Authlib skip the nonce check. (decided by triage, 2026-12-29)
- A database fault after a matching `state` answers 500 and still clears
  `calcify_sign_in`, because the epic plan has a matching `state` use the
  cookie up whether or not sign-in succeeds. The callback catches the fault
  once, logs it with its traceback and builds the 500 itself, since an
  exception that leaves the handler cannot carry a `Set-Cookie`. (decided by
  triage, 2026-12-29)
- The secrecy check in `tests/test_api_sign_in.py` looks for each part of the
  sign-in cookie (state, nonce and PKCE verifier) as well as the whole value,
  and for every access token the stub hands out, including the one in the
  answer with no ID token. (decided by triage, 2026-12-29)

## Review-pass rules

- A check for a blank claim anywhere in `calcify.db` outside `Identity`'s own
  construction is a finding: the rule lives in one place. S4 choosing between
  userinfo and the ID token is a separate rule on raw provider answers and
  stays in S4. (decided by triage, 2026-12-29)
