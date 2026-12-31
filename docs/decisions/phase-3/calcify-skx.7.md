# E3.7 Template edits reach open instances: review decisions

Epic `calcify-skx.7`. This file ranks below the
[design](../../design/2026-11-21-caldav-storage.md), the
[phase plan](../../plans/phase-3/README.md) and the
[epic plan](../../plans/phase-3/calcify-skx.7.md).

## Accepted as is

- A write to an open instance ends, with no write and no warning, when the
  copy holds the instance's UID nowhere, also on a try made after an
  incomplete sync pass. So an instance that another client moved is not
  changed when the copy had not seen the move at the first try and the next
  pass fails to sync the list it moved to: the first try syncs the old list,
  the copy then holds the task nowhere, and `Steps.retry` runs after every
  pass. `TaskActions._change_instance` in `src/calcify/reactor/actions.py`
  does what the table in section 2 of the epic plan says for "the task
  nowhere". It is a known limit of the same kind as the one in section 5 of
  that plan: an instance in a list that could not be loaded is not changed.
  The copy can't tell a deleted task from one in a list it has not synced,
  and making a write depend on whether the pass was complete would put the
  failure rule of `Steps` into every write. (decided by triage, 2026-12-30)
- When the list an instance was in no longer holds its UID and several other
  lists do, `TaskActions._change_instance` changes the first of them in the
  order of the copy, whatever its status or template. The epic plan covers
  one other list. A wrong pick needs the same UID in three lists, or a
  finished duplicate in one list and a move of the open instance to a later
  one. One UID in several lists is already a fault of another client, and
  code that ranks the candidates would handle a state that is not expected
  to happen. (decided by triage, 2026-12-30)

## Deferred

- The five fields an instance copies from its template (title, notes,
  priority, tags, alarm) are named in three places: `new_instance` in
  `src/calcify/model/instances.py` creates with them, and in
  `src/calcify/reactor/actions.py` `_copied_fields` compares them and
  `TaskActions._rewrite` writes them. A field added to templates and to only
  some of the three gives an edit that writes nothing or leaves the field
  stale, and neither the type checker nor a test reports it. One definition
  belongs in `calcify.model`, beside `new_instance`, with the rule that an
  instance without a due date gets no alarm, used for creating, comparing
  and rewriting. The epic plan keeps `calcify.model` unchanged in this epic
  (section 1), and sharing only within `actions.py` would leave
  `new_instance` as a second list and pass the fields to `replace` as
  untyped keywords. The lists agree today. (decided by triage, 2026-12-30)

## Rework agreed

- The test of an instance that a waiting Update leaves alone, in
  `tests/reactor/test_actions.py`, is two tests and not one with a branch on
  a `moved` parameter. One is criterion 5 of section 2 of the epic plan: the
  instance is finished or off the template in its own list while another
  list holds an open task with its UID. The other is the instance moved to
  another list and finished or off the template there. Each name says which
  rule a failure breaks. The tests of a moved and of a deleted instance keep
  their `seen` parameter: its two ids are criteria 1 and 2, and both end in
  the same assertions. (decided by triage, 2026-12-30)
- In `tests/reactor/test_applying_edits.py`, the helper that adds the
  template whose Update sets `priority=5` is named for the priority and
  returns nothing, and the instance that triggers it is named to match. The
  tests of un-completing tell the title, which the template edit sets, from
  the priority, which the Update sets, so a name that says "rename" for the
  Update says the opposite of what is asserted. (decided by triage,
  2026-12-30)
- A start that fails is tested once, by
  `test_a_start_that_fails_raises_the_error_and_leaves_nothing_running` in
  `tests/reactor/test_applying_edits.py`. It covers a checkpoint that can't
  be loaded, one that can't be saved on the first start and a template feed
  that can't be subscribed to, and asserts the error raised, the ended
  subscriptions and that no task is left. The test in
  `tests/reactor/test_reactor.py` that checked only that the two checkpoint
  cases raise is removed. The remaining test stays in the file of edits
  because the template feed is one of its three cases and the epic plan
  lists the three as one criterion. (decided by triage, 2026-12-30)
- `test_what_writes_nothing` in `tests/reactor/test_applying_edits.py` takes
  the `TemplateChange` itself as its parameter and tells it to the feed, with
  no branch in the body. A label turned into a change by a `match` with a
  fallback case lets a mistyped or new label run as the setting-off case.
  (decided by triage, 2026-12-30)

## Review-pass rules

None.
