# E5.3 Task states: review decisions

## Accepted as is

## Deferred

## Rework agreed

- `edit` in `src/calcify/codec/lines.py` spells out the three edits of a
  property's first line as separate branches, matching the `COMMENT` table in
  plan section 2.1: no old line (the new one is added), the first line is
  replaced or removed, and a new line goes before the old first one. The last
  case puts both lines in the old line's slot, and a comment there says so,
  because no position may move before the insertions at the end of `edit`.
  (decided by triage, 2027-01-01)
- `FirstLine` stays a pair of fields and is not split into one type per
  operation: it has one caller, `_comment`, which never builds the pair that
  does nothing. The docstring of `line` says that `None` only makes sense with
  `replaces`. (decided by triage, 2027-01-01)
- The comment in `_check` above the blocked-reason refusal says directly that
  the state is checked as well as the reason, and why: a reason kept through a
  state change would leave the old `COMMENT` as if another client had written
  it, and it would come back as the reason at the next blocking.
  (decided by triage, 2027-01-01)
- The docstring of `FULL` in `tests/test_api_tasks.py` says that it sets every
  field of `TaskPatch` but the state and its reason, and that the task is
  therefore to do. `TO_DO = FULL` depends on the state being unset, so `FULL`
  never gains a state. (decided by triage, 2027-01-01)
- The section headers in `src/calcify/api/schemas.py` all have the form
  `# --- Name ---…`, with a space between the name and the dashes, so that one
  search finds every section. The `Templates` header keeps that form.
  (decided by triage, 2027-01-01)
- `move`, which moves a task to another list with its ETag unchanged, is a
  public method of `InMemoryTaskStore` in `tests/support/task_store.py`, next
  to `put` and `remove`, and has a test in `tests/test_task_store.py`.
  `SkipStore` in `tests/test_api_skip.py` and `RefusingStore` in
  `tests/reactor/helpers.py` inherit it and do not define their own, so no
  subclass of the store writes its `_tasks`. Story S5 touches
  `tests/support/task_store.py`, `tests/test_task_store.py` and
  `tests/reactor/helpers.py` for this, beyond the plan's file list.
  (decided by triage, 2027-01-01)

## Review-pass rules

- A thing another client can do to the server is a public method of
  `InMemoryTaskStore`. A subclass of it in the tests does not read or write
  its private attributes. (decided by triage, 2027-01-01)

- In `src/calcify/codec/lines.py`, an element of the list that `edit` builds is
  one content line, folded or not. A place that puts more than one line in an
  element carries a comment saying so. (decided by triage, 2027-01-01)
