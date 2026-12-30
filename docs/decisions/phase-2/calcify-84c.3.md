# E2.3 Member admin routes: review decisions

Stories of epic `calcify-84c.3`. This file ranks below the design, the
[phase plan](../../plans/phase-2/README.md) and the
[epic plan](../../plans/phase-2/calcify-84c.3.md).

## Accepted as is

- A stream opened while its own member is being removed can register after
  the removal has been told, and then stays open until its next keep-alive
  session check. `Membership.subscribe` does not compare the subscriber's id
  with the members it read. The phase plan allows a removed member's stream to
  close "at its next keep-alive at the latest", and the session check stays in
  one place, the keep-alive. (decided by triage, 2026-12-30)

## Deferred

- `_Pending` in `src/calcify/api/membership.py` and `Changes` in
  `src/calcify/state/subscriber.py` are the same queue with a different
  element type and limit. One generic class with a limit serves both, and
  carries the note on why it is not an async generator. It waits for a story
  that may touch both `calcify.api` and `calcify.state`; the E2.3 epic plan
  keeps `calcify.state` out of this epic. (decided by triage, 2026-12-30)

## Rework agreed

- The comment on the member check in `_stream` (`src/calcify/api/events.py`)
  says what the order gives: the end of the member changes is seen before a
  task event that is ready at the same time, and one task or list event may
  still follow a removal that lands while an event is being sent. The loop
  does not change, because no order is promised between member and task
  events. (decided by triage, 2026-12-30)
- In `tests/test_api_events.py`, the call that `start_sign_in` returns gives
  the callback's response. `provider_sign_in` checks the 302 and reads the
  token, and `test_a_failed_sign_in_sends_nothing` asserts the 500 status
  itself. (decided by triage, 2026-12-30)
- The two race tests in `tests/test_api_events.py` share one helper for their
  ending (read the snapshot, collect what comes before the marker, assert
  "in the snapshot or exactly one event"), so each test shows only its
  interleaving. (decided by triage, 2026-12-30)
- A route asks for the attached `Context` with `AttachedContext`, a public
  alias defined beside `attached_context` in `src/calcify/api/context.py`, as
  `SignedInMember` sits beside `require_member`. No router writes
  `Annotated[Context, Depends(attached_context)]` out or keeps its own alias
  for it. (decided by triage, 2026-12-30)
- `test_a_rename_and_a_removal_reach_the_open_streams` in
  `tests/test_api_members.py` reads the rename from all three streams, the
  renamed member's included, and asserts that the removed member's stream ends
  with nothing more on it. A stream's content is asserted, not discarded,
  whenever the plan says what it holds. (decided by triage, 2026-12-30)

- The schema test that deletes a `members` row with SQL and checks the
  `ON DELETE CASCADE` on `sessions` is named
  `test_deleting_a_member_row_deletes_its_sessions`. "Removing a member" means
  `Database.remove_member`, which keeps the row and deletes the sessions
  itself; that operation is tested in `tests/db/test_database.py`.
  (decided by triage, 2026-12-29)

## Review-pass rules

- In test names and comments, "remove" a member means
  `Database.remove_member` (the row stays, marked removed). Deleting a
  `members` row is called "delete". (decided by triage, 2026-12-29)
