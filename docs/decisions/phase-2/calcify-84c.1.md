# E2.1 Write path: review decisions

Stories S1 to S6 of the [epic plan](../../plans/phase-2/calcify-84c.1.md)
(`calcify-84c.1`). This file ranks below the design, the
[phase plan](../../plans/phase-2/README.md) and the epic plan.

## Accepted as is

- For an object `CalDavStore.create` has just stored, the href the store holds
  is the path of the `PUT` the server accepted. That path counts as the href
  the server gave (epic plan, choices 1 and 3): it is recorded once, when the
  server accepts the create, and is never rebuilt from the UID afterwards. A
  sync report that names the object replaces it with the report's href. The
  read-back does not carry the server's spelling of the href out of the
  multiget, as the server has just accepted that exact path.
  (decided by triage, 2026-12-30)

## Deferred

## Rework agreed

- `InMemoryTaskStore.sync` reports `removed` in a fixed order: the UIDs the
  token's snapshot held, in the order it held them, then the UIDs created
  through the store since, in the order they were created. The snapshot keeps
  the created UIDs in an insertion-ordered dict, not a set, so the order does
  not depend on the hash seed. The order is a property of the fake only: the
  plan gives `removed` no order and the CalDAV store promises none.
  (decided by triage, 2026-12-29)
- `_Snapshot`'s class docstring says what it is: what a token's holder knows,
  which is the list when the token was issued plus what has been created
  through the store since. The dataclass stays frozen, as no field is
  reassigned. (decided by triage, 2026-12-29)
- The sync-after-create and sync-after-update cases in
  `tests/test_task_store.py` are two tests, not one parametrized test that
  picks its setup by parameter. (decided by triage, 2026-12-29)
- The failure test for `CalDavStore` writes makes the `PUT` and the `DELETE`
  themselves fail: the store loads a seeded task through a `Proxy`, the proxy
  stops, and then `create` and `delete` raise `StoreError` that is not a
  `Conflict`, with a message that names the `PUT` or `DELETE` and not the
  password. A store opened on a dead port fails in list discovery, which
  `tests/store/test_lists.py` already covers. (decided by triage, 2026-12-30)
- `CalDavStore.create` records the new object's href in both places itself,
  in `record.created` before the read-back and in `_hrefs` after it.
  `_read_back` only reads and returns the task. When the read-back fails the
  object is in `created` and not in `_hrefs`: the next sync reports it, and
  until then a write to it is a `Conflict`. (decided by triage, 2026-12-30)
- A `PUT` that the server refuses on create raises `Conflict` with the message
  `the server refused to create task <uid>`, which covers 412,
  `no-uid-conflict` and 404 alike. `already exists` is kept for the refusal
  the store makes from its own map without sending.
  (decided by triage, 2026-12-30)
- The rule that reads raise `StoreError` and writes raise `NotFound` for a
  list the store does not manage is stated by two helpers, one for reads and
  one for writes, over one lookup. No helper takes the exception class as an
  argument. (decided by triage, 2026-12-30)
- The docstring of `CalDavStore.update` names the one exception to "only the
  fields calcify models change": a new status removes `PERCENT-COMPLETE`
  (phase plan 1.2). It agrees with the docstring of `codec.update`, which owns
  the rule. (decided by triage, 2026-12-30)

## Review-pass rules

- A test in `tests/` that is parametrized does not branch on which parameter
  it received. Cases that need different setup are separate tests.
  (decided by triage, 2026-12-29)
- A test does not assert the order of `DeltaSync.removed` across stores: only
  the fake's order is fixed. (decided by triage, 2026-12-29)
- A test that a store write fails for a reason other than a conflict must
  reach the write request: the list is discovered and the task's href is held
  before the server goes away. (decided by triage, 2026-12-30)
- A write method of `CalDavStore` gets its list's URL from the helper for
  writes, so an unmanaged list is `NotFound`. (decided by triage, 2026-12-30)
- A caller in `State` that syncs one list picks the helper by what a failed
  sync must do there: `_sync_list` where the `StoreError` is the answer,
  `_sync_list_or_log` where the caller carries on without the sync.
  (decided by triage, 2026-12-30)
