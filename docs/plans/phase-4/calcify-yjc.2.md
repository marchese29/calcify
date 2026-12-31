# E4.2 Skip: epic plan

Epic: `calcify-yjc.2` (lane Domain). Date: 2026-12-31.

This epic makes `POST /lists/{list}/tasks/{uid}/skip` real: it creates the next
instance and then cancels the task [5.7, 6.4]. It also makes a schedule edit
count from a skipped predecessor. Numbers in brackets are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
and the [phase plan](README.md), whose 1.2 and 1.4 are the contract. The files
in `docs/decisions/phase-4/` bind it too. It is planned against `main` at
`e154b61`, which has the contract, the phase test, E4.1 and E4.3.

## 1. Stories

Each is stacked on the one before it.

| Key | Story | Track |
| --- | --- | --- |
| S1 | Work out the next instance of a skipped task | full |
| S2 | Count a schedule edit from a skipped predecessor | full |
| S3 | Skip a task through the API | full |

**Files.** Anything else a story needs is a finding for triage.

- S1: `src/calcify/model/instances.py`, `src/calcify/reactor/actions.py`,
  `tests/test_instances.py`.
- S2: `src/calcify/reactor/actions.py`, `tests/reactor/test_template_edits.py`.
- S3: `src/calcify/model/ports.py`; in `src/calcify/api/`, a new `skip.py`,
  `tasks.py`, and `context.py` only for the move of `_holds_list` (section 2);
  new `tests/test_api_skip.py` and `tests/test_api_skip_caldav.py`;
  `tests/test_api_stubs.py`; the marker in `phase_tests/test_phase_4.py`; the
  Status paragraph of `README.md`.

Not `calcify.app`, `calcify.state`, `calcify.store`, `calcify.codec`,
`api/schemas.py`, `reactor/steps.py` or `reactor/reactor.py`. E4.4 runs beside
this epic and edits the last two and `app.py`. Both epics edit
`phase_tests/test_phase_4.py`, each only for its own marker, and `README.md` in
different sections.

## 2. How it is built

**Shared with the reactor (S1).** Two pure functions move from `TaskActions`
to `calcify.model.instances`, and `TaskActions` calls them:

- the due date of an instance of a template that follows a given task at a
  given moment by the template's schedule. It passes on the earlier task's due
  date only if that task is of the same template (today's `_next_due`);
- the instance a `CreateAction` makes after a given task: list, due rule,
  assignee rule, copied fields and `prev_uid`, for a UID the caller gives.

The reactor keeps `_derived_uid` and its namespace. No behavior of the reactor
changes in S1.

**The rule for skip (S1)** has the signature fixed by the phase plan (1.1):

```python
def next_after_skip(
    instance: Task, template: Template, members: Collection[Member], *, skipped: datetime, timezone: ZoneInfo
) -> Task | None: ...
```

- It uses the first action of `template.on_completed` that is a `CreateAction`
  whose `template_id` is the template's own. Without one it returns `None`.
- The UID is `uuid5(namespace, instance.uid)` with the namespace
  `1b0216de-2a4e-44e9-bce3-abb0fbd32e2d`. Neither may ever change, and the code
  says so. The list, the time and the template are not part of the name.
- It raises `UnwritableTask` when the due date is past the last year: for an
  `OverflowError`, and for a calendar schedule that has no point left, where
  `next_due` returns `None`. The reactor keeps treating these as it does today.

**The route (S3).** The writes are in `calcify.api.skip`, and the handler in
`tasks.py` only calls it inside `answering_refusals(takes_if_match=False)`. In
order:

1. Find the task in `Context.reader` by list and UID. `NotFound` if it is not
   there, `WrongStatus` if it is not open.
2. If it names a template that the database holds, work out the next instance,
   with the time from `Context.clock` in whole seconds as on completing. The
   database is read with `run_in_threadpool`, as `api/templates.py` does.
3. If there is a next instance and no list holds its UID, create it. A
   `NotFound` from the create means the target list is gone, which is 422 and
   not 404. A `Conflict` leads to one `writer.sync()` and then to the table in
   the phase plan (1.4).
4. Cancel the task with `writer.change(..., if_match=None)`. The change checks
   again that the task is open, and changes only the status.
5. If step 4 raises `WrongStatus` or `NotFound` and **this call** created the
   next instance, delete that instance at the ETag the create returned, then
   raise the refusal of step 4. A failed delete does not change the answer:
   `Conflict`, `NotFound` and `WrongStatus` mean that somebody else has it now
   and are logged as info, and a `StoreError` is logged as a warning. Log lines
   name tasks by UID only.

Any other error of step 4 leaves the next instance in place, and skipping again
finishes the job. That includes a `Conflict` after three refusals: the task is
still open then.

**Two skips at once need no lock.** `State.create` publishes the instance and
returns, and the call then queues for the task's list with nothing awaited in
between. So a second skip that finds the instance held queues behind the first,
finds the task cancelled and answers 409. It created nothing, so it deletes
nothing. The code notes that no `await` may come between the create's return
and the cancel.

**`_holds_list`** in `api/tasks.py` answers whether a list is still held. Skip
needs it too, so it moves to `api/context.py`. There is no second copy.

**The port (S3).** `TaskWriter` gains `async def sync(self) -> None`. `State`
has it, and `State` is the only implementation. The docstring of `TaskReader`
says that the api uses it too (handed on by E4.3).

**A schedule edit after a skip (S2)** is a change to `_due_again` only. A
predecessor that is cancelled gives the due date by the shared function, with
the reactor's clock in place of the completion time. As with "today", a try
made later uses the later time.

## 3. The stories

### S1. Work out the next instance of a skipped task

The household is in `America/Los_Angeles`. "Tuesdays" is `FREQ=WEEKLY;BYDAY=TU`
from 2027-01-05, and the skipped instance is due Tuesday 2027-01-19 unless a
criterion says otherwise.

1. On Tuesdays, the next instance is due 2027-01-26 when skipped on
   2027-01-20, and also when skipped early, on 2027-01-13. Skipped on
   2027-02-03, two points late, it is due 2027-02-09.
2. On an after-completion schedule of three days, skipped on 2027-01-20, it is
   due 2027-01-23, whether the skipped instance was due 2027-01-19 or
   2027-02-19.
3. With no schedule it has no due date and no alarm. With an offset of 4 hours
   it is due 4 hours after the skip, whatever the schedule is.
4. The day of the skip is the household's: a skip at 2027-01-27T07:00:00Z,
   still Tuesday the 26th there, of an instance with no due date gives
   2027-02-02. One at 2027-01-26T07:00:00Z, still Monday, gives 2027-01-26.
5. The result is open, copies title, notes, priority, tags and alarm from the
   template and not from the skipped task, and has the template's id and the
   skipped task's UID as `prev_uid`. It has no start.
6. Its list is the action's, or the template's when the action names none, also
   when the skipped instance is in a third list.
7. A rotation goes to the member after the skipped instance's assignee, passing
   over members who are gone. A fixed member who is gone, and the rule
   "nobody", give no assignee.
8. `None` for a template with no actions, one that only creates another
   template, and one whose only action on itself is an update.
9. With several actions the first create of the template itself is used, also
   when a create of another template and an update of its own come before it. A
   second create of itself with another list and due rule is ignored.
10. The UID for the instance `bin` is `adf2b859-b0fd-5855-a5cb-b25000eedec3`.
    It is the same for another time of skipping, another list and an edited
    template, and different for another instance.
11. `UnwritableTask`, and never `OverflowError` or a task without a due date:
    for an offset that ends past the year 9999, and for Tuesdays when the
    skipped instance is due on the last day of the year 9999.
12. `codec.create` writes the result for a due day, a due time and no due date,
    and it reads back as the same task.
13. The tests in `tests/reactor/` pass unchanged, the literal UIDs of
    `tests/reactor/test_actions.py` included.
14. The working out of an action's list, due date and assignee, and the check
    that the earlier due date is of the same template, are each in the code
    once.

### S2. Count a schedule edit from a skipped predecessor

Each criterion edits the schedule of a template whose open instance names a
cancelled predecessor, and checks the instance that is then stored.

1. Today is 2035-01-01. The predecessor is of the same template and was due
   Tuesday 2035-01-02. The pattern becomes `FREQ=WEEKLY;BYDAY=TU,FR`: the
   instance is due Friday 2035-01-05.
2. The same with the edit on 2035-01-10, after the skipped day: the instance is
   due Friday 2035-01-12.
3. With a predecessor of another template, due 2035-01-02, only the edit
   counts: made on 2035-01-01 with that pattern, it gives 2035-01-02.
4. On an after-completion schedule of three days, the instance is due three
   days after the household's day of the edit, whatever the predecessor's due
   date. This is the `cancelled` case taken out of
   `test_without_a_completion_the_new_schedule_counts_from_today`: at
   `LATE_EVENING` it gives 2027-01-08, not 2027-01-05.
5. A predecessor in another list than the instance counts too.
6. The other cases of that test stay as they are and pass: not held, open
   again, and completed without a time. So do the tests for a completed
   predecessor.
7. A new schedule with no due date takes the due date and the alarm away.
8. An edit that leaves the schedule as it was does not move the due date.
9. A try made a day later on an after-completion schedule counts from the later
   day.

### S3. Skip a task through the API

Over the in-memory store unless a criterion says otherwise. "Bins" is a
template on Tuesdays from 2027-01-05 that creates itself in `errands` with a
rotation, and its open instance T is in `chores`.

**The normal case**

1. Skipping T gives 200 and a `WriteResult` with T's list, UID and new ETag.
   The stored T is cancelled and otherwise as it was. The store holds one other
   task, in `errands`, which is what `next_after_skip` gives for the clock's
   time and the current members.
2. When the response arrives, a subscriber of the local copy has exactly a
   `TaskAdded` for the next instance and then a `TaskUpdated` for T. They
   become `task.upserted` and `task.removed` with reason `skipped`. The create
   reaches the store before the update.
3. A one-off task, an instance of a template that doesn't create itself, and an
   instance of a deleted template are only cancelled: 200, one write, and only
   `task.removed`. For a template that creates another one, that one is not
   created.
4. With the reactor running, a skip runs none of the template's actions. The
   store holds what criterion 1 says after another sync.

**Refusals**

5. An unknown list and an unknown UID are 404. A completed and a cancelled task
   are 409, so skipping twice is 200 and then 409 with one next instance.
   Nothing is written.
6. 422, with T open, nothing cancelled and no `task.removed`, when the next
   instance can't be made: its target list is not held, its due date is past
   the last year, or the store raises `UnwritableTask`.
7. A `StoreError` from the create is 502 and T stays open. The answer 409 is
   given when the cancelling write is refused three times: T is open, the next
   instance stays, and skipping again gives 200 with still one next instance.
8. A stale `If-Match` is ignored. Without a session, and with a dead one, the
   answer is 401.

**A `Conflict` from the create** (phase plan, 1.4). In each case `sync` is
called once.

9. The server has the UID and the copy doesn't: 200, T is cancelled, and there
   is one next instance. The same when that instance is already completed, and
   when it is in another list than the target.
10. The sync finds the target list gone: 422. T is open in the store, and no
    `task.removed` is sent.
11. The sync fails, or finds the list but not the UID: 502 and T is open.
    Skipping again once the server recovers creates the next instance and
    cancels T.

**Stops and races**

12. A stop between the two writes: the cancel fails with a `StoreError`, which
    is 502, and a new local copy is loaded from the same store. Skipping again
    gives 200. There is one next instance, unchanged, also when it was edited or
    completed in between.
13. Another client completed T first and the copy doesn't know: 409. The next
    instance this call made is gone from the store, and T is as they left it.
    When another client cancelled T, the same. When it deleted T, 404, and the
    next instance is gone too.
14. As 13, but the next instance was already held before the call: it stays.
15. As 13, but the delete is refused because somebody changed the next instance,
    or fails with a `StoreError`: the answer is still 409, the instance stays,
    and one log line names it by UID and holds none of its text.
16. Another client changed T's title first: 200, and the cancelled task has
    their title.
17. Two skips at once, the second sent while the first waits for the answer to
    its create: 200 and 409, one next instance, and no delete.

**On a real CalDAV server**

18. T has an alarm and a line calcify doesn't model. After the skip it has
    `STATUS:CANCELLED`, both are as they were, and the ETag in the response is
    the server's. The next instance is in its list with `X-CALCIFY-PREV` and
    `X-CALCIFY-TEMPLATE`.
19. T is completed by a direct write that the copy has not seen: 409, and the
    server holds T alone, completed.

**The rest**

20. A test in `tests/test_api_stubs.py` pins the shape of the route: no header,
    no body, and a 200 with `WriteResult`. No stub is left, so `CASES`,
    `IMPLEMENTED` and the tests that use them go. The module is renamed for what
    remains, the shapes of the routes.
21. The `xfail` marker of `test_postpone_skip_and_history` is removed, and the
    test passes on Radicale and on Stalwart. Its steps do not change, and the
    marker of `test_jmap_push` is not touched.
22. The README's Status paragraph says that skipping and history are
    implemented and mentions no stub.

No test sleeps or relies on how long something takes: the tests hold and
release the store's answers, and use the attached clock. The Stalwart end gate
applies to S3.

## 4. Choices made here

- **An instance made by an earlier, failed skip is not deleted** when a repeated
  skip finds the task finished elsewhere. By then somebody may have seen it, and
  its ETag is not known to be calcify's. The chore can then be there twice, as
  the phase plan accepts by limiting the delete to "this call".
- **The delete after a lost race is tried once.** Trying again would need a
  queue like the reactor's for a case that takes two failures at once. The
  warning in the log is what is left.
- **S2 is its own story.** It changes a rule of the reactor that a reviewer
  should judge without the route in the way.

## 5. Handed on

Neither blocks a story.

- **A start beside a due date set by a schedule edit.** The E4.1 plan (section
  5) left it open whether E4.2 takes this. It does not. Skip makes no instance
  with a start, so it does not make the fault more common, and the fix belongs
  with moving the shared rule out of the codec, which is the Storage lane's.
  `calcify-vu8` has the shared rule. The fault itself, a rewrite dropped with a
  warning, should be added to that bead.
- **`OverflowError` from the codec** for a due time with no UTC form (E4.1 plan,
  section 5) still has no bead that `bd search overflow` finds.
