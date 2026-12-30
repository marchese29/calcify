# E3.6 Built-in rules: review decisions

Epic `calcify-skx.6`. This file ranks below the
[design](../../design/2026-11-21-caldav-storage.md), the
[phase plan](../../plans/phase-3/README.md) and the
[epic plan](../../plans/phase-3/calcify-skx.6.md).

## Accepted as is

## Deferred

## Rework agreed

- `TaskActions._delete` in `src/calcify/reactor/actions.py` ends a delete
  quietly when the follow-up is already gone, however that is found out. The
  store reports a task the server no longer has as `Conflict`, and `State`
  raises `NotFound` when the copy lost the task while the delete waited for
  the list's lock. Both are caught there and logged as one info line that is
  true for every case: the task was changed or deleted elsewhere, so it is
  left alone. Neither reaches the failure rule's "dropped ..., which cannot
  work" warning: by the epic plan's table a follow-up that is gone is over,
  and deleting a follow-up between two polls is an ordinary household action.
  (decided by triage, 2026-12-30)
- The move case of `test_a_follow_up_that_was_touched_stays` in
  `tests/reactor/test_uncomplete.py` gives the task in the other list the
  ETag it had before the move. The in-memory store gives every `put` a new
  ETag, so a move through `put` is kept by its ETag alone and the test passes
  with the kept ETags keyed by UID only. Radicale's ETag is a hash of the
  object's text, so a follow-up moved there unchanged keeps its ETag, and only
  the list in the key keeps it from being deleted (epic plan, section 4).
  (decided by triage, 2026-12-30)
- `FollowUps.untouched` in `src/calcify/reactor/follow_ups.py` is named
  `completion_if_untouched`. It returns the completion the follow-up was
  created for, or `None`, and the old name read as a yes or no question at the
  two call sites that make the story's central decision.
  (decided by triage, 2026-12-30)

## Review-pass rules

- A reactor test that shows a follow-up is kept because it is in another list
  gives the moved task an unchanged ETag. A server may keep the ETag of a task
  whose text did not change. (decided by triage, 2026-12-30)
