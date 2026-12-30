# E3.4 Reactor: review decisions

Epic `calcify-skx.4`. This file ranks below the
[design](../../design/2026-11-21-caldav-storage.md), the
[phase plan](../../plans/phase-3/README.md) and the
[epic plan](../../plans/phase-3/calcify-skx.4.md).

## Accepted as is

- S3 has no reactor-level test that a waiting write is given up after
  `MAX_TRIES` complete passes, so nothing in S3 fails if `Reactor` passes the
  wrong `complete` flag to `Steps.retry`. The counting is tested in
  `tests/reactor/test_steps.py`, and S3's criteria do not ask for giving up.
  S4's criterion 8 does: its test of "the pass in which it is given up saves"
  drives a write through `MAX_TRIES` complete passes on a running reactor, and
  fails when the flag is lost. The test belongs to S4 and is not written twice.
  (decided by triage, 2026-12-30)

## Deferred

## Rework agreed

- The reactor test of the order of the actions completes the instance at a
  time that differs from the fake clock, for a completion by a change and for
  one by a sync. A reactor that takes the clock's time for an instance that has
  a `COMPLETED` fails it. (decided by triage, 2026-12-30)
- `test_a_write_is_not_tried_again_once_its_completion_is_gone` runs each of
  its cases for a completion with a time and for one without. Reopening an
  instance that was completed without a time leaves `completed` empty on both
  sides, so only the status check in `Reactor._still_completed` stops the
  retry, and this case pins it. (decided by triage, 2026-12-30)
- `Reopened` carries `template_id: TemplateId`, as `Completed` does.
  `what_happened` has already ruled out a task that names no template, so
  E3.6 reads the id from the value and adds no `None` guard.
  (decided by triage, 2026-12-30)
- The log line for a change that could not be handled names the kind of change
  and, for a task change, the task's UID. It does not print the change's repr,
  which holds whole tasks with their titles, notes, tags and assignees.
  (decided by triage, 2026-12-30)
- The reactor tests of catching up run with the fake clock well after both the
  checkpoint and the completions: the start, an instance that is new to the
  copy, the two restarts and falling behind. Completions made while calcify
  was down lie between the checkpoint and the clock, so a reactor that starts
  from its clock when a checkpoint is saved fails them.
  (decided by triage, 2026-12-30)
- A checkpoint save that fails at a `SyncFinished` is caught where it is made,
  in the `SyncFinished` case of `Reactor._handle`, and logged with its
  traceback as a checkpoint that could not be saved. The checkpoint in use
  moves only after a save that worked. The save on the first start is not
  caught and comes out of `run`. (decided by triage, 2026-12-30)

## Review-pass rules

- A test of a rule that picks between two sources of a value (here a task's
  own `COMPLETED` and the clock) gives the two sources different values.
  Fixtures whose defaults make them equal do not test the rule.
  (decided by triage, 2026-12-30)
- A log line in `calcify.reactor` names a task by its UID and never prints a
  `Task` or a change that holds one. (decided by triage, 2026-12-30)
