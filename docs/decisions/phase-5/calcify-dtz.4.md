# Decisions: calcify-dtz.4 (Chores own their turns and history)

## Accepted as is

## Deferred

## Rework agreed

- The comment above `Task.created` and `Task.modified` in `src/calcify/model/tasks.py` states what the codec does: a caller's value is ignored, `create` writes `CREATED`, `update` never changes it, and both are left out of `==` because a written task would otherwise never equal the one asked for. S4 picks a chore's newest instance by `created`, so the comment must not read as if an edit renews it. (decided by triage, 2027-01-01)

## Review-pass rules
