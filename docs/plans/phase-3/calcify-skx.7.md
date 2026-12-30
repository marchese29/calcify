# E3.7 Template edits reach open instances: epic plan

Epic: `calcify-skx.7` (lane Storage). Date: 2026-12-30.

This epic makes an edit of a template rewrite its open instances, unless the
template opts out. It is the last epic the phase test needs, so it removes that
test's marker. Numbers in brackets are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
[6.6, 6.7] and the [phase plan](README.md), whose 1.4 and 1.5 are the contract
for all of it. The files in `docs/decisions/phase-3/` bind it too. It is planned
against `main` at `acad2b5`, which has every other epic it waits on.

## 1. Stories

Each is stacked on the one before.

| Key | Story | Track |
| --- | --- | --- |
| S1 | A write to an open instance follows it to another list | full |
| S2 | Work out what a template edit writes | full |
| S3 | Apply template edits as they are made | full |

**Files.** Anything else a story needs is a finding for triage.

- S1: `src/calcify/reactor/actions.py`, `src/calcify/reactor/follow_ups.py`,
  `tests/reactor/`.
- S2: `src/calcify/reactor/` (`actions.py`, and a new module for the rewriting
  if that reads better), `tests/reactor/`, and `src/calcify/app.py` only to pass
  `TaskActions` the clock.
- S3: `src/calcify/reactor/` (`reactor.py`, `__init__.py`), `src/calcify/app.py`
  to pass the template feed, `tests/reactor/`, `tests/test_startup.py`,
  `phase_tests/test_phase_3.py` for the marker only, `tests/support/stalwart.py`
  for the request limit only, and the Status paragraph of `README.md`.

The lane is Storage, but the phase plan puts the work in `calcify.reactor`
(section 3). Nothing changes in `calcify.model`, `calcify.state`,
`calcify.store`, `calcify.db` or `calcify.api`.

**What is there already.**

- `TemplateCatalog` in `calcify.api` is a `TemplateFeed` and tells each edit as
  a `TemplateUpdated`, with the template before and after.
- `FollowUps.change` writes to an open instance and moves the kept ETag on only
  if nobody had touched it. Every write of this epic goes through it.
- `Step` takes no `completion` for a template edit. Such a step does not hold
  the checkpoint back.
- `State.change` writes nothing, and publishes nothing, when the change leaves
  the task as it is.

## 2. S1: A write to an open instance follows it to another list

This settles the item deferred in `docs/decisions/phase-3/calcify-skx.5.md`:
**the write follows the instance.** An Update today is bound to the list the
instance was in when the Update was asked for. S1 changes that for the Update
and gives S2 one function for "change this open instance of this template".

On each try the instance is looked up in the copy by its UID:

| The copy holds | Then |
| --- | --- |
| The task in the list it was in when the write was asked for | That one is changed |
| The task only in another list | That one is changed |
| The task nowhere | Over, with no write and no warning |
| A task found this way that is not open, or not of the template | Over, with no write |

If the writer raises `NotFound`, the instance left its list while the write was
being made. That is how a move the copy had not seen yet shows itself. The step
then **waits**, as for a `Conflict`, and the next pass looks the instance up
again. If it was in fact deleted, that try ends quietly. The tries are limited
by the failure rule as for any other step.

Only the `NotFound` of the writer is treated so. One that says a template is
gone still drops the step (phase plan, 1.5).

Acceptance criteria. The tests run a real `Reactor` with `TaskActions` on a real
`State` over the in-memory store:

1. An Update fails with `StoreError`. The instance is then moved to another list
   by another client. At the next pass it gets the new values in the list it is
   now in, and no step waits.
2. The instance was moved by another client and the copy has not seen it when
   the Update is first tried. The first try makes no change, and the next pass
   writes the new values in the new list. No warning says that the update was
   dropped.
3. The same as 1 and 2 with the instance deleted and not moved: nothing is
   written, nothing waits after the next complete pass, and that pass saves the
   checkpoint.
4. With the same UID open in two lists, an Update changes both, each once, also
   when one of the two writes fails first.
5. An instance that is completed, cancelled or taken off the template in its
   own list is left alone, even if another list holds an open task with its UID
   that appeared after the Update was asked for.
6. An untouched follow-up that was moved, with an unchanged ETag, and then
   changed by a waiting Update is still kept when its predecessor is reopened.
7. The existing tests in `tests/reactor/` pass. One that asserts the old
   binding to a list may change, and the implementer's report names it.

## 3. S2: Work out what a template edit writes

`TaskActions` gets a method that takes a `TemplateUpdated` and gives the writes
for it, as `deletes` does for a reopening: one `Write` per open instance the copy
holds now, in any list, and none made by the method itself. `TaskActions` is
given the reactor's clock, for "today". Nothing calls the method yet, so nothing
changes for a user.

### Which edits write

`after` decides whether edits apply, and comparing `before` with `after` decides
what is rewritten:

| Changed | Rewritten |
| --- | --- |
| Any of title, notes, priority, tags, alarm | All five |
| The schedule | The due date and the alarm |
| Both | All of these, in **one write** per instance (phase decisions file) |
| Only the list, the actions or the setting | Nothing |
| Anything, with `apply_edits_to_open_instances` off in `after` | Nothing |

An instance without a due date never gets an alarm, because an alarm is relative
to it. The list, assignee, start, status and predecessor stay as they are.

### What each try does

What is rewritten is fixed by the edit. The values are read again on each try:

- **The template** is read from `Definitions`. If it is gone, the step can't
  work and is dropped. If its setting is now off, the step is over with no
  write: the values it would write may come from an edit made after that.
- **The instance** is found by S1's function.
- **The due date** is worked out for the instance as it is held, so also again
  when `State` makes the change again after a refusal:
  - By `next_due`, if the copy holds the predecessor in any list, and it is
    completed and has a completion time. `previous_due` is the predecessor's due
    date if it is an instance of the same template, and `None` otherwise.
  - Otherwise by `first_due`, with today in the household's timezone.

Acceptance criteria, for the writes called on a real `State` over the in-memory
store:

1. An edit of each of the five fields alone writes all five: an instance whose
   other four were changed by another client gets the template's values for them
   too. Its due date, start, assignee, predecessor and list are
   unchanged.
2. Every open instance in every list is written once. Completed and cancelled
   instances, instances of other templates and one-offs are not written.
3. An edit of only `list_id`, `on_completed` or the setting (off to on and on to
   off) gives no writes. So does any edit with the setting off in `after`. An
   edit that turns the setting on and changes the title writes.
4. A schedule edit works the due date out from a completed predecessor, for an
   after-completion and a calendar schedule, with the predecessor in another
   list than the instance. The predecessor's completion time, the clock and the
   instance's old due date are on different days, so that a mix-up fails.
5. A calendar schedule comes after the predecessor's due day as well, if the
   predecessor is of the same template, and ignores that day if it is not.
6. `first_due` with today is used when there is no predecessor, the copy does
   not hold it, it is open again, it was cancelled, or it has no completion time.
   A clock at a moment that is a different day in UTC and in the household's
   timezone shows whose day is used.
7. An instance that gains a due date gains the template's alarm. One that loses
   its due date loses its alarm in the same write. One that keeps a due date gets
   the template's alarm, also over one another client set. A schedule edit leaves
   the title, notes, priority and tags as they are.
8. A title edit of an instance without a due date gives it no alarm, and is
   written.
9. An edit of the title and the schedule is one `update` call per instance and
   one `TaskUpdated` in the copy.
10. An instance that already has the values is not written.
11. An edit another client made to a field the edit does not rewrite survives,
    also when the copy had not seen it and the first write was refused.
12. A try after a second edit writes the values of the template as it now is. A
    try after the setting was turned off, or for an instance that was completed,
    cancelled or taken off the template since, writes nothing and raises
    nothing. A try after the template was deleted raises `NotFound`.
13. The clock is read at each try: one made a day later uses the later day.
14. The name of each write holds the instance's UID and the template's id, and
    no title, note, tag or assignee.

## 4. S3: Apply template edits as they are made

`Reactor` is given a `TemplateFeed` beside the task feed, and `calcify.app`
passes the `TemplateCatalog` it already makes. The reactor still imports nothing
from the api [8]. The `Actions` protocol gets S2's method. Each write runs as a
`Step` without a completion.

### Following two feeds

- **One thing at a time.** The reactor never handles a template edit and a task
  change at once, nor an edit during the catch-up on start. `Steps` and the kept
  ETags rest on that. An edit waits for the change being handled, and the other
  way round. A lock or one merged queue both do.
- **One moment.** There is still no `await` between subscribing to the tasks and
  reading them.
- **The first checkpoint still means "following".** On a first start the
  template subscription is in place before the checkpoint is saved. The tests
  that run calcify as a process use that save as their signal.
- **Falling behind.** When either subscription ends, only that one is replaced.
  The task feed then catches up as today. Template edits that were dropped are
  lost, and a warning says so. It takes 100 edits during one write.
- **Ending.** Cancelling `run`, or an error that ends it, ends both halves and
  both subscriptions. The error comes out as itself, not wrapped in a group.
- **An error while an edit is handled** is logged with the template's id and
  does not stop the next change of either feed. The log never prints a
  `Template`, which holds titles, notes and members.
- `TemplateAdded` and `TemplateDeleted` do nothing.

### The phase test

The marker of `test_phase_3` is strict, so it has to go in the story that makes
the test pass. S3 also takes the item deferred in
`docs/decisions/phase-3/calcify-skx.md`: run the phase tests on Stalwart with the
limit on requests per account on, and leave it on if they pass.

Acceptance criteria. 1 to 10 run a real `Reactor` with `TaskActions` in memory:

1. A `TemplateUpdated` from the feed rewrites the open instances with no sync
   after it. A `TemplateAdded`, a `TemplateDeleted` and an edit with the setting
   off write nothing.
2. While a trigger's write is held up, an edit writes nothing. Once it is
   released, the edit reaches the instance that trigger made, too. While an
   edit's write is held up, a completion runs no action until it is released.
   The same holds for an edit made during the catch-up on start.
3. One instance's write fails with `StoreError`: the others are written, and the
   failed one is written at the next `SyncFinished`, once. That pass saves the
   checkpoint, also if the write fails again.
4. A waiting edit whose template is edited again ends with the newest values and
   no extra write after them. One whose template is deleted is dropped with a
   warning.
5. An edit's write that fails for `MAX_TRIES` complete passes is logged as an
   error and dropped.
6. Un-completing deletes a follow-up that only a template edit changed, and one
   that an edit and an Update both changed, in either order. It keeps one that a
   person edited before the template edit, and one where the person's edit made
   the server refuse the edit's first write [6.7].
7. A completion after an edit makes its follow-up from the edited template, with
   the due date by the new schedule.
8. After the template subscription ends for falling behind, the next edit is
   applied, a warning was logged, and no trigger ran again. After the task
   subscription ends, an edit is still applied.
9. An error while an edit is worked out is logged with the template's id and
   none of its text. The next edit and the next completion are handled.
10. Cancelling during an edit's write ends `run` with `CancelledError` and both
    subscriptions. A checkpoint that can't be loaded, one that can't be saved on
    the first start, and a template feed that can't be subscribed to each come
    out of `run` as the error raised, with nothing left subscribed or running.
11. On the CalDAV test server, in `tests/test_startup.py`, with a poll interval
    of 60 seconds: "Empty" has an open instance without a due date and "Start"
    has one and is opted out. A `PATCH` gives "Empty" a new title, a schedule
    and an alarm. Within 5 seconds its instance on the server has the new title,
    a `DUE` and a `VALARM`, and a fresh snapshot has the new title. "Start" is
    renamed first. After "Empty" has changed, its instance on the server still
    has the old title.
12. `phase_tests/test_phase_3.py` has no `xfail` marker and no other change, and
    passes on Radicale and on Stalwart. A step after 10 that fails because of
    calcify is S3's to fix if the fault is in its files. Otherwise it is a
    finding for triage, and the marker stays until that is settled.
13. `uv run pytest phase_tests --caldav-server=stalwart` is run with
    `rateLimitAuthenticated` left at Stalwart's default. If it passes, the
    override and its comment go. If not, both stay. The implementer's report
    gives the outcome.
14. The README's Status paragraph no longer says that template edits don't reach
    open instances. It says that an edit does, unless the template opts out.

The Stalwart end gates apply to S3.

## 5. Choices made here

- **A schedule edit replaces a due date set by an offset.** "Empty dishwasher",
  made to be due 4 hours after "Start", gets its due date from its own schedule
  when that schedule is edited. The design gives the new schedule the say [6.6],
  and the offset belongs to another template's action.
- **A postponed instance loses its new date** when the schedule is edited, for
  the same reason. An edit of only the title keeps it.
- **Turning the setting on applies nothing by itself.** The next edit does.
- **A setting turned off while a write waits stops that write.** The instance
  keeps its old values.
- **A new title that arrives together with a due date that can't be written is
  not written either,** as both are one write. This happens when another client
  gave the instance a start that is after the new due date, or that is a day
  where the due date is a time. The write is dropped with a warning (phase plan,
  1.5). Clearing the start would throw away another client's data.

Known limits, none new to the phase plan's "until the next edit":

- An edit made while calcify is stopping, or while the reactor waits to be run
  again after an error, does not reach the open instances.
- An instance the copy does not hold at the edit is not changed. That covers one
  in a list that could not be loaded, and one that `POST .../instances` is
  writing from the old template at that moment.

## 6. Handed to later epics

- **E3.10** tests a template edit made while the CalDAV server is down, on a
  real server.
- **Reminders checks:** if Reminders writes a `DTSTART` on calcify's tasks, the
  dropped write in section 5 may be common. Whoever checks that should look for
  its warning in the log.
