# E3.4 Reactor: epic plan

Epic: `calcify-skx.4` (lane Domain). Date: 2026-12-30.

This epic builds the reactor up to the point where it calls the actions. It
follows the local copy, works out which instances were completed, runs their
templates' actions in order, tries failed writes again, and keeps the
checkpoint. The actions are a stand-in, and nothing is wired into the app: E3.5
does both. Numbers in brackets are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
[3, 5.2, 5.6, 8] and the [phase plan](README.md), whose 1.2, 1.4 and 1.5 are the
contract for all of it. The other files in `docs/decisions/phase-3/` bind it
too. It is planned against `main` at `c9937bd`.

## 1. Stories

Each is stacked on the one before.

| Key | Story | Track |
| --- | --- | --- |
| S1 | Say when a sync pass has ended, and give every held task | full |
| S2 | Try failed task writes again | full |
| S3 | Run a template's actions when an instance is completed | full |
| S4 | Catch up after a restart from the checkpoint | full |

**Files.** Anything else a story needs is a finding for triage.

- S1: `src/calcify/state/local_copy.py`, `tests/state/`, and one test in
  `tests/test_api_events.py` (section 2).
- S2: a new `src/calcify/reactor/` with `__init__.py` and `steps.py`, and a new
  `tests/reactor/`.
- S3 and S4: `src/calcify/reactor/` and `tests/reactor/`.

Not `calcify.model`, `calcify.app`, `calcify.api` or `calcify.db`. E3.8 runs
beside this epic in the Server lane.

`calcify.reactor` imports only `calcify.model` from calcify. It gets the feed,
the reader, the definitions, the checkpoint, the actions and a clock from
whoever constructs it. Its tests run it on a real `State` over `WatchedStore`,
with fakes of the definitions, the checkpoint and the actions. They wait for a
condition with a time limit, and never sleep for a fixed time and then look.

## 2. S1: Say when a sync pass has ended, and give every held task

`State` implements `TaskReader`, and `State.sync` publishes `SyncFinished`.

- **`began`** is read once the pass has the pass lock and before it looks up the
  lists. The clock is a `now` argument of `load_state`, with the real time as
  its default, as `open_store` has it. So `calcify.app` does not change.
- **A pass that raises or is cancelled** publishes no `SyncFinished`. It has not
  shown anything, and the next pass follows.
- **Why the checkpoint can trust the order.** A completion through the API reads
  its time and then queues for the list's lock, with no wait between. A pass
  that began later queues behind it. So the completion is published before the
  `SyncFinished` whose `began` is after it.

**The tests that exist.** Publishing after every pass breaks 56 tests, tried on
a copy of `main`: 55 in `tests/state/`, and
`test_a_backlog_of_changes_does_not_put_off_the_comments` in
`tests/test_api_events.py`. The second queues exactly `MAX_PENDING_CHANGES`
changes, and `SyncFinished` is now one more. It queues one task less. In
`tests/state/`, `pending` leaves out `SyncFinished`, and a second helper gives
everything. So only the tests that count up to the limit or read
`subscription.changes` themselves change. No assertion about task or list
changes gets weaker.

Acceptance criteria:

1. A pass publishes one `SyncFinished`, after every change of that pass: list
   removals, renames, new lists with their tasks, and task changes. A pass that
   changes nothing publishes only it.
2. `began` is the clock's time before the pass's first call to the store, shown
   with a clock that moves during the lookup. For a pass that waited for another
   one, it is a time after the first pass ended.
3. `complete` is true when the lookup and every list worked, including a pass
   that loads a new list, one that removes a list, and one with no lists.
4. `complete` is false when the lookup fails, when a new list can't be loaded,
   and when one held list of two can't be synced. The other list's changes are
   still published before it. The next pass that works is complete.
5. A pass whose lookup raises something other than a `StoreError`, and one that
   is cancelled, publish no `SyncFinished`. The next pass does.
6. A completion that is being written when a pass begins is published before
   that pass's `SyncFinished`.
7. A write outside a pass publishes no `SyncFinished`, also when it is refused
   and its list is synced.
8. `State.tasks()` gives every held task of every list, open, completed and
   cancelled, and the same UID in two lists twice. It is a plain function.
9. After subscribing and calling `tasks()` with no `await` between, a task
   stored by a later write is in the changes and not in the tasks, and one
   stored before is in the tasks and not in the changes.
10. basedpyright accepts `State` where a `TaskReader` is asked for.

## 3. S2: Try failed task writes again

The failure rule of phase plan 1.5, on its own, in `reactor/steps.py`. E3.5,
E3.6 and E3.7 give it their steps.

What it works on:

- **A completion** is the completed instance and the time it counts as
  completed at: its `COMPLETED`, or the reactor's clock when it has none. Two
  completions are the same if the instance's UID and its `COMPLETED` value are.
- **A step** is one task write: a name for the log, an async function of no
  arguments, and the completion of its trigger. The completion is left out for
  an un-completing or a template edit. The function may be called again after it
  raises `StoreError` or `Conflict`.

What a step raises decides what happens to it:

| Raised | Then |
| --- | --- |
| `StoreError`, `Conflict` | It waits, and is logged once as a warning |
| `NotFound`, `WrongStatus`, `UnwritableTask`, `OverflowError` | It can't work: logged as a warning and dropped |
| Any other `Exception` | It is a bug: logged with its traceback and dropped, as `Polling` does, so that one bad task can't stop every chore |

Cancelling passes through. A Create whose UID is already on the server raises
`Conflict` in the store, but that means "done" (phase plan, 1.4). E3.5's write
handles it, so it never reaches this rule.

The rule offers: run a step now; try the waiting ones again, told whether the
pass was complete; drop what waits for an instance; say whether a given
completion has a step waiting; and say whether any trigger's step waits. Whether
an instance is still completed is asked through a function it is constructed
with.

Acceptance criteria:

1. A step that succeeds is called once, whatever is retried later.
2. A step that raises `StoreError` or `Conflict` waits. A step run after it
   still runs in the same pass.
3. Waiting steps are tried again in the order they were first run, across
   triggers. One that fails again keeps its place, and does not stop those after
   it.
4. A step that raises each of the exceptions in the table's second and third
   rows is logged and never called again, both on its first run and on a retry.
   Only the third row logs a traceback.
5. Failing on the first run does not count as a try. A step that then fails at
   10 complete passes is logged as an error, naming the step, and never called
   again. After 9 it still waits.
6. A pass that is not complete tries the steps again and does not count, however
   many there are. Complete passes before and after it add up.
7. Before a retry, a trigger's step is dropped if its instance is no longer
   completed with the same completion time. Such a step is not called. A step
   without a completion is not checked.
8. The question "does any trigger's step wait" is false when only steps without
   a completion wait, and becomes false once the last trigger's step succeeds,
   is dropped, or is given up.
9. Dropping what waits for an instance leaves other instances' steps and the
   steps without a completion.
10. Cancelling a step in flight raises `CancelledError` out of the rule.

## 4. S3: Run a template's actions when an instance is completed

A pure function says what happened to a task, and `Reactor.run` follows the
feed.

**What happened** is `Completed`, `Reopened` or neither, from a `TaskUpdated`.
The table is phase plan 1.4. The template is the one the task names after the
change: a client that drops calcify's properties while completing makes it a
one-off [11]. `Reopened` is found and tested here, and the reactor does nothing
for it until E3.6.

**One change at a time.** The reactor handles each change to its end before it
reads the next. That gives the order the phase test looks for, and it is what
makes "every change before the `SyncFinished` is handled" true. A slow server
makes the reactor wait, and if it falls too far behind it subscribes again (S4).
No lock is held while it waits, so syncs and the API go on.

**The seam to E3.5** is a protocol in `calcify.reactor`. For one action, its
position in `on_completed` and the completion, it gives the writes to make:

- It is asked when the action's turn comes, after the writes of the actions
  before it were tried. An Update gives one write for each instance that is open
  at that moment, and so sees what an earlier Create made.
- It makes no write itself. Each write it gives becomes one step.
- An action whose template is gone gives no writes, and logs that.

**A trigger** reads the template once, through `Definitions.template`, and keeps
the actions it read. A new completion of an instance first drops what still
waits for that instance's earlier one. Completion times are whole seconds, so
two completions can have the same one, and S2's check before a retry can't tell
them apart.

An unexpected error while a change is handled, such as a database that can't be
read, is logged with its traceback. The reactor goes on with the next change.

Acceptance criteria:

1. The pure function gives `Completed` for open to completed and for cancelled
   to completed, and `Reopened` for completed to open. It gives neither for an
   edit of an open task, an edit of a completed one (also of its completion
   time), open to cancelled, completed to cancelled, and any of the first three
   on a task that names no template after the change.
2. Completing an instance runs the template's actions in order, each with its
   position, its action and the completed instance. This holds for a completion
   by a sync and for one by `State.change`, which needs no sync.
3. The second action is asked for its writes only after the first one's were
   tried, also when the first one's failed.
4. A completed one-off, an instance of an unknown template and a template with
   no actions ask for nothing and log no error.
5. Adding, editing, cancelling, reopening and deleting an open instance ask for
   nothing. So does a completed instance that is edited, reported again by a
   sync, or deleted. A completed instance that is new to the copy is S4's.
6. The template is read when the trigger starts: one replaced after the
   instance was made and before it is completed runs the new actions.
7. A write that raises `StoreError` is tried again at the next `SyncFinished`,
   with the actions the trigger started with, also if the template was changed
   or deleted since. The writes of that trigger that succeeded are not repeated.
8. A write that waits does not stop another instance's trigger.
9. With a write waiting, reopening the instance means that it is never tried
   again. Reopening and completing it again with the same completion time runs
   the whole trigger once more, and the old write is not tried beside the new
   one.
10. An instance completed without a completion time runs its actions, with the
    clock's time as the time it counts as completed at. A retry has the same
    time, also when the clock has moved.
11. An unexpected error from the definitions, or from asking an action for its
    writes, is logged. The next completion still runs its actions. For an
    action, so do the trigger's other actions.
12. Cancelling `run` while a write is in flight ends it, and its subscription is
    released.

## 5. S4: Catch up after a restart from the checkpoint

Phase plan 1.5, "The checkpoint". `Reactor.run` first loads the checkpoint, then
subscribes and reads `TaskReader.tasks()` with no `await` between.

- **On start** it runs the triggers of the held instances completed at or after
  the checkpoint, in the order of their completion times, and then reads the
  changes. A trigger that starts this way follows every rule of S3.
- **On the first start** it saves the current time, in whole seconds rounded
  down, and runs nothing.
- **New to the copy and already completed**: the trigger runs if the completion
  is at or after the checkpoint held at that moment.
- **At each `SyncFinished`** the waiting steps are tried again first. Then, if
  the pass was complete and no trigger's step waits, `began` is saved, in whole
  seconds rounded down. It is saved at every such pass. The phase plan allows
  skipping it when nothing changed, but the last completion is often a moment
  after the last saved time. A template edited later would then run its new
  actions for that old completion at the next start.
- **When the subscription ends** for falling behind, the reactor subscribes
  again and does the same as on start. What waits is kept. A completion that
  still has a step waiting is not started again, on this path or as one that is
  new to the copy, because its retry does what is left.
- **Failures.** If the checkpoint can't be loaded, or can't be saved on the
  first start, `run` raises. E3.5 decides what the app does. A later save that
  fails is logged, the old checkpoint stays in use, and the next pass tries
  again.

Acceptance criteria:

1. With a checkpoint, a start runs the triggers of instances completed at it and
   after it, oldest completion first, and none completed a second before it.
   Open and cancelled instances and one-offs run nothing.
2. With no checkpoint, a start runs nothing, for completions before and after
   the current time, and saves the current time without its fraction.
3. A held instance that is completed without a completion time runs nothing on
   start. Nor does one that is new to the copy.
4. A completed instance that is new to the copy runs its actions if it was
   completed at or after the checkpoint, and not if it was completed before.
   A list that appears with old completed instances in it runs nothing.
5. An instance completed while the start's triggers run is handled once.
6. After a complete pass, the saved time is its `began` without the fraction. A
   pass that is not complete saves nothing.
7. The save comes after the triggers of every completion the pass brought in: it
   has not happened while one of their writes is held up.
8. While a trigger's step waits, no pass saves. The pass in which it succeeds
   does, and so does the pass in which it is given up.
9. A waiting step with no completion does not stop a save. No such step comes
   from the reactor yet, so S2's criterion 8 is the test, and the reactor uses
   that answer.
10. A complete pass with no task change saves too.
11. A second reactor, started with the first one's checkpoint and the same tasks
    after a complete pass, asks for nothing. One started after the first was
    cancelled between a trigger's two writes asks for both again.
12. After falling behind, the reactor runs the triggers of instances completed
    at or after the checkpoint that it had not read, and follows later changes.
    A write that waited before is tried at the next `SyncFinished` and not
    twice, and the other writes of its trigger are not repeated.
13. A `save` that raises is logged, and the next complete pass saves. A `load`
    that raises comes out of `run`.

## 6. Choices made here

- **A completion without a time that is new to the copy runs nothing.** The
  phase plan settles this only for a start. There is no time to compare with the
  checkpoint, and running it would bring back old chores when a list appears.
- **An instance is looked up by its UID in every list** before a retry, as the
  design does for a predecessor [4.2]. Moving a completed instance to another
  list then does not lose its waiting follow-up. It does run the trigger again
  if the completion is after the checkpoint: Creates are harmless, as their UID
  is held, and an Update is repeated.
- **A completed instance whose completion time is changed** loses the follow-up
  that still waits, by the phase plan's rule. It needs a failed write and an
  edited completion time at once, and a person can start the chore by hand.
- **After falling behind**, what a restart misses is missed too: a completion
  without a time, one dated before the checkpoint, and a reopening.
- **A database that can't be read when a trigger starts** loses that trigger. It
  is a local SQLite file, so this means a broken disk or a bug, and the log has
  the traceback.

## 7. Handed to later epics

- **E3.5** implements the action seam and wires the reactor into the app with
  `StoredDefinitions` and `StoredCheckpoint`. It decides what the app does when
  `run` ends with an error, and cancels `run` before the store and the database
  close. Its Create write treats `Conflict` as done, and derives the UID from
  the instance's own `COMPLETED`, not from the time it counts as completed at.
- **E3.6** acts on `Reopened`, with steps that have no completion. It checks
  that the template exists, as the phase plan asks (1.4).
- **E3.7** adds the template changes to the loop, with steps that have no
  completion and read the template again on each try.

The phase test's marker stays, and `uv run pytest phase_tests` passes after
every story, because nothing the app does changes.
