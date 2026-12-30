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

## Review-pass rules

- A check for a blank claim anywhere in `calcify.db` outside `Identity`'s own
  construction is a finding: the rule lives in one place. S4 choosing between
  userinfo and the ID token is a separate rule on raw provider answers and
  stays in S4. (decided by triage, 2026-12-29)
