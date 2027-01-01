# Decisions: calcify-dtz.4 (Chores own their turns and history)

## Accepted as is

- `tests/support/reactor.py` holds `reacting` and `SavedCheckpoint`, moved there from `tests/test_api_skip.py` in S4 (calcify-dtz.4.4), although the epic plan's file list for S4 does not name it. `tests/test_api_skip.py` and `tests/test_api_instances_caldav.py` both run a reactor beside the app, and one shared helper is better than two copies. (decided by triage, 2027-01-01)

## Deferred

- The rule for ordering tasks by `created` (compared as instants, one without it older than any that has it) is `_age_rank` in `src/calcify/api/history.py`, private to the API layer. S4 (calcify-dtz.4.4) needs the same rule for `newest_instance` in `calcify.model.turns` (epic plan 2.4 step 2), and the model cannot import from `calcify.api`. S4 moves the rank next to `Task` in `src/calcify/model/tasks.py` and has both `finished_since` and `newest_instance` use it; it does not write the rule a second time. Left in the API layer until then because S2 is its only user. (decided by triage, 2027-01-01)

## Rework agreed

- The comment above `Task.created` and `Task.modified` in `src/calcify/model/tasks.py` states what the codec does: a caller's value is ignored, `create` writes `CREATED`, `update` never changes it, and both are left out of `==` because a written task would otherwise never equal the one asked for. S4 picks a chore's newest instance by `created`, so the comment must not read as if an edit renews it. (decided by triage, 2027-01-01)
- The docstring of `wire_finished_task` in `src/calcify/api/wire.py` states its precondition plainly: the task's `finished_at` must not be `None`. The module docstring of `src/calcify/api/history.py` names both things the module holds: the chain behind a task, and the tasks finished since a time. (decided by triage, 2027-01-01)
- `tests/test_api_instances.py` has a test that starts a template whose rule is a fixed current member, with an empty body, and expects an instance with no assignee (epic plan S3 criterion 8). S4 (calcify-dtz.4.4) changes this test's expected answer, so the change of behavior shows in its diff. (decided by triage, 2027-01-01)
- The migration tests in `tests/db/test_templates.py` insert old rows in the form the release stored them: compact JSON with raw UTF-8, as pydantic's `model_dump_json()` writes it, not `json.dumps` defaults, which escape the accent and the emoji. A test of a migration step runs on the stored bytes of the release before it (epic plan S3, "The migration", and criterion 13). (decided by triage, 2027-01-01)
- `tests/test_api_skip.py` proves that an unskip gives the turn back (epic plan S4 criterion 12) with a test that fails when the unskip leaves the follow-up behind: only the skipped task is held, the skip gives the next member, the skip is taken back, and a Start with an empty body gives that same member. A second skip cannot prove it, because it derives the same UID and is handed the instance that was left. The claim that a skip counts from a newer instance than the skipped one is a separate test with a single skip. (decided by triage, 2027-01-01)
- `test_doing_a_chore_once_does_not_use_up_a_turn` in `tests/test_api_instances.py` proves that a one-time instance is not counted (epic plan S5 criterion 4) with instances put in the store at known times: an ordinary one held by `sam` with an earlier `created`, and a one-time one held by `dan` with a later `created`. A one-time start and an ordinary Start then both give `dan`; if the one-time instance were counted, both would give `sam`. Instances made through Start in the in-memory store have no `created`, so they tie and a random UID decides, which proves nothing (epic plan section 3, closing paragraph). (decided by triage, 2027-01-01)

## Review-pass rules
