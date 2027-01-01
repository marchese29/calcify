# Decisions: calcify-dtz.4 (Chores own their turns and history)

## Accepted as is

## Deferred

- The rule for ordering tasks by `created` (compared as instants, one without it older than any that has it) is `_age_rank` in `src/calcify/api/history.py`, private to the API layer. S4 (calcify-dtz.4.4) needs the same rule for `newest_instance` in `calcify.model.turns` (epic plan 2.4 step 2), and the model cannot import from `calcify.api`. S4 moves the rank next to `Task` in `src/calcify/model/tasks.py` and has both `finished_since` and `newest_instance` use it; it does not write the rule a second time. Left in the API layer until then because S2 is its only user. (decided by triage, 2027-01-01)

## Rework agreed

- The comment above `Task.created` and `Task.modified` in `src/calcify/model/tasks.py` states what the codec does: a caller's value is ignored, `create` writes `CREATED`, `update` never changes it, and both are left out of `==` because a written task would otherwise never equal the one asked for. S4 picks a chore's newest instance by `created`, so the comment must not read as if an edit renews it. (decided by triage, 2027-01-01)
- The docstring of `wire_finished_task` in `src/calcify/api/wire.py` states its precondition plainly: the task's `finished_at` must not be `None`. The module docstring of `src/calcify/api/history.py` names both things the module holds: the chain behind a task, and the tasks finished since a time. (decided by triage, 2027-01-01)
- `tests/test_api_instances.py` has a test that starts a template whose rule is a fixed current member, with an empty body, and expects an instance with no assignee (epic plan S3 criterion 8). S4 (calcify-dtz.4.4) changes this test's expected answer, so the change of behavior shows in its diff. (decided by triage, 2027-01-01)
- The migration tests in `tests/db/test_templates.py` insert old rows in the form the release stored them: compact JSON with raw UTF-8, as pydantic's `model_dump_json()` writes it, not `json.dumps` defaults, which escape the accent and the emoji. A test of a migration step runs on the stored bytes of the release before it (epic plan S3, "The migration", and criterion 13). (decided by triage, 2027-01-01)

## Review-pass rules
