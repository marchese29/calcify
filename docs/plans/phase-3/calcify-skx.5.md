# E3.5 Actions: epic plan

Epic: `calcify-skx.5` (lane Domain). Date: 2026-12-30. Second version: section 8
says how the findings on the first were handled.

This epic makes a template's actions real. A Create makes the follow-up of a
completed instance, and an Update changes a template's open instances. The last
story wires the reactor into the app, so from then on completing an instance
works. Numbers in brackets are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
[4.2, 5.3 to 5.7, 6.1 to 6.3] and the [phase plan](README.md), whose 1.3 to 1.5
are the contract for all of it. The files in `docs/decisions/phase-3/` bind it
too. It is planned against `main` at `30733ec`, which has E3.1 to E3.4 and the
phase test.

## 1. Stories

Each is stacked on the one before.

| Key | Story | Track |
| --- | --- | --- |
| S1 | Create the follow-ups of a completed instance | full |
| S2 | Update a template's open instances | full |
| S3 | Run the reactor in the app | full |

**Files.** Anything else a story needs is a finding for triage.

- S1: a new `src/calcify/reactor/actions.py`, `src/calcify/reactor/__init__.py`,
  `src/calcify/model/assignment.py`, a new `tests/reactor/test_actions.py`,
  `tests/test_assignment.py`, and a new `tests/reactor/helpers.py` for the fakes
  that move out of `tests/reactor/test_reactor.py`.
- S2: `src/calcify/reactor/actions.py`, `tests/reactor/test_actions.py`,
  `tests/reactor/helpers.py`.
- S3: `src/calcify/app.py`, `tests/test_startup.py`, and the Status paragraph of
  `README.md`. This is the exception to lane ownership that the phase plan
  agrees to. Also `tests/support/stand_in.py`, so that the test proxy takes a
  write, and one test in `tests/store/test_write.py` that relied on its
  refusing one (section 5).

Not `reactor.py`, `steps.py`, `calcify.state`, `calcify.store`, `calcify.db`,
`calcify.api` or `phase_tests/`.

**Beside E3.8.** E3.8 runs in the Server lane. Its S1 merged after `30733ec`. It
also edits `app.py` (one argument of `Context`), `tests/test_startup.py` (a
`timezone` in `Settings`) and the Status paragraph, and S3 here builds on those
lines. Its S2 is tests only. No story here needs E3.8.

## 2. How it is built

One class in `reactor/actions.py` implements the `Actions` protocol of
`reactor.py`. It is given a `TaskWriter`, a `TaskReader`, a `Definitions` and
the household's timezone. `calcify.reactor` still imports only `calcify.model`
from calcify.

**Where the work happens.** `writes` says which writes an action needs and makes
none. What a write can only know when it is made, it works out inside its
`call`, which may run again hours later:

| | Worked out in `writes` | Worked out in `call`, on every try |
| --- | --- | --- |
| Create | Nothing. It always gives one write | Whether the UID is held, the template, the members, the due date |
| Update | Whether the template exists, the members, the open instances | The new fields, from the instance as it then is |

So a follow-up made after an outage has the template's fields as they are by
then. E3.7 could not repair it, as it reaches only instances that exist. And an
`OverflowError` from a due date is raised in the call, where the failure rule
drops the step.

The E3.4 plan says that an action whose template is gone gives no writes. For a
Create, the call raises `NotFound` instead, and the failure rule logs and drops
it. The outcome is the same, and it also holds on a retry.

**No ETags are kept here.** Nothing would read them before E3.6, which adds
that. `TaskWriter.create` and `change` return the stored task, so a write has
the ETag at hand.

## 3. S1: Create the follow-ups of a completed instance

**The UID** is a UUIDv5 in a namespace fixed in the code, a random UUID made for
this story. The name is `<position>:<time>:<uid of the instance>`. The time is
the instance's own `completed` in UTC, as `20261230T120000Z`, and empty when it
has none. It is never the time the instance counts as completed at. The UID is
last because it may hold any character. Once released, neither the namespace nor
the format may change: a restart would then create follow-ups again.

**Done already.** A call whose UID is held in any list writes nothing, and logs
nothing.

**A `Conflict` from `create`** ends the step, as the phase plan says, but it does
not prove that the task exists. The store raises it when the server has the UID,
and also when the server answers 404, as it may if the list was deleted there
and the copy has not noticed yet. The call can't tell the two apart, and it
found the UID in no list just before. So it logs a warning with the derived UID
and the list, saying that the server refused the create and that the follow-up
may be missing. The message never says that the follow-up exists. In the 404
case the follow-up is lost, as it is for a list already known to be gone
(criterion 14), and the log now says so in both. A `Conflict` from anywhere else
is not caught.

**The due date.** `offset_due` or `next_due`, from the time the instance counts
as completed at (`Completion.at`). `previous_due` is the completed instance's due
date only if it is an instance of the template being created.

**The assignee.** A pure function in `calcify.model.assignment` picks it from
the rule, the completed instance's assignee and the current members. The search
in a rotation runs over the rotation as written and skips members who are gone.
So with A, B, C and B removed, the one after B is C, not A.

**An Update** gives no writes until S2. Nothing is wired in, so nobody sees that.

Tests ask the class for its writes and call them, on a real `State` over
`WatchedStore`. Those that need the failure rule or the checkpoint run a real
`Reactor`. Unless a criterion says otherwise, `Completion.at` equals the
instance's `completed`. "LA" is `America/Los_Angeles`.

Acceptance criteria:

1. The new instance is open, has the created template's title, notes, priority,
   tags and id, and names the completed instance as `prev_uid`. This holds when
   the action creates its own template and when it creates another one.
2. One derived UID is pinned as a literal in a test, for a completion with a
   time, and one for a completion without. The UID differs when any one of the
   instance's UID, the position and the completion time differs. The same moment
   written in another timezone gives the same UID.
3. Two equal Create actions in one template make two instances.
4. The list is the action's, or the created template's when the action names
   none.
5. Due dates, in LA, for an instance completed at 2027-01-15T07:30:00Z, which is
   the evening of the 14th there:
   - `OffsetDue` of 4 hours: 2027-01-15 03:30 in LA. Of 1 day: 2027-01-15.
   - `P4D` after completion: 2027-01-18.
   - No schedule: none.
6. `FREQ=WEEKLY;BYDAY=TU`, instance due Tuesday 2027-01-19 and completed on
   Monday 2027-01-18: its own template is next due 2027-01-26. Another template
   with that pattern, created by the same completion, is due 2027-01-19.
7. An instance completed without a time is due from `Completion.at`, and its UID
   does not change when `Completion.at` does.
8. An alarm is copied when the new instance has a due date, also one from an
   offset for a template with no schedule. It is left out when there is none.
9. The assignee, as a table over the pure function:
   - Fixed: the member, or nobody if the member is gone. Nobody: nobody.
   - Rotation A, B, C: after A comes B, and after C comes A. After nobody, and
     after a member not in the rotation, comes A.
   - With B gone: after A comes C, and after B comes C. With A gone, after
     nobody comes B.
   - A rotation of one gives that member again. One with nobody left gives
     nobody.
10. The rotation follows the completed instance's assignee as it is at
    completion: reassigning it by hand first changes who is next. It does so also
    when the action creates another template.
11. If the UID is held in any list, open or finished, the call makes no store
    write and logs no warning. If the store's `create` raises `Conflict`, the
    call returns, one warning names the derived UID and the list, and the
    reactor has no step waiting: the next complete pass saves the checkpoint.
    This is tested for a server that has the UID while the copy does not, and
    for a `Conflict` scripted in the store while no list has the UID, which
    stands for the 404. The trigger's other actions still run in both.
12. Through a reactor: a create that fails with `StoreError` is made at a later
    pass, once. When the server took the task and only the answer was lost, the
    next pass brings the task in and no second one is written.
13. A template edited between a failed try and the retry gives the new instance
    its new title. A template that is gone, on the first try or by the retry,
    creates nothing, logs a warning, and leaves nothing waiting. The trigger's
    other actions still run.
14. A list that the copy knows is gone, a task the store calls unwritable, and a
    due date past the year 9999 are each dropped with a warning and no
    traceback. The other actions still run.
15. A reactor stopped between a trigger's two creates, and a second one started
    from the same checkpoint and tasks, leave one instance from each action.
16. The log lines name tasks by UID and hold no title, note, tag or assignee.
17. `tests/reactor/test_reactor.py` changes only by the fakes it now imports.

## 4. S2: Update a template's open instances

`writes` gives one write for each instance of the template that the copy holds
open when it is asked. Each is a `TaskWriter.change` with `if_match=None`, so a
refused one is made again to the instance as it then is.

- The change sets the fields that are not `KEEP`. `None` clears.
- An instance with no due date gets no alarm. Its other fields are still set.
- An instance that is no longer open, or no longer of the template, when the
  change is applied is returned as it is, so nothing is written. Calcify never
  changes a finished instance [5.5].
- A template that is gone gives no writes, and that is logged.
- If the update assigns a member who is gone, the assignee is left as it is and
  the other fields are set (section 6).

Acceptance criteria:

1. Each field of `InstanceChanges`, set alone, changes that field of an open
   instance and no other. This covers `None` for the notes, the alarm and the
   assignee, priority 0, and empty tags. The list, due date, start, status,
   template and predecessor never change.
2. Every open instance of the template is changed, in every list. Completed and
   cancelled ones, instances of other templates, and one-offs are not. Nor is
   the instance whose completion ran the action.
3. An instance made by an earlier Create of the same trigger is changed. One
   made by a later Create is not.
4. An alarm for an instance with no due date is left out, while the title in the
   same update is set. An instance beside it with a due date gets both.
5. An instance that already has the values is not written.
6. When another client changed the instance first, the update is made to its
   version: that client's change to another field survives.
7. An instance that is completed or cancelled in another client, or loses its
   template, before the write or before a retry, keeps that state and gets none
   of the update's fields. Nothing is left waiting.
8. With two open instances and a store that refuses one of them with
   `StoreError`, the other is written once. Only the refused one is tried again
   at the next pass.
9. A template that is gone gives no writes, logs a warning, and changes none of
   the tasks that still name it.
10. An update that assigns a member who is gone leaves the assignee and sets the
    title in the same update.
11. basedpyright shows that `writes` handles every kind of `Action`, with no
    fallback case.

## 5. S3: Run the reactor in the app

The lifespan builds the reactor from `State`, `StoredDefinitions`,
`StoredCheckpoint`, the config's timezone and the time in UTC, and runs it as a
task beside `Polling`. It starts once the lists have loaded and does not hold up
serving, as catching up may take many writes.

**Stopping.** The reactor and the polling are cancelled and waited for before
the store and the database close. A stop in the middle of a write is what the
derived UIDs and the checkpoint are for.

**When `run` ends with an error.** That means the checkpoint could not be
loaded, or not be saved on the first start. The error is logged with its
traceback, and `run` is started again after 60 seconds, for as long as it takes.
Serving goes on. Calling `run` again on the same reactor loads the checkpoint
again and catches up, so nothing completed in between is lost, except on a first
start, where there is no checkpoint yet.

The tests run calcify on the CalDAV test server. They write the templates into
the database and the first instances onto the server, so that they do not need
E3.8. On a first start they wait until the database has a checkpoint before they
complete anything.

**The test proxy.** Criteria 6 to 8 run calcify behind `Proxy` from
`tests/support/stand_in.py`, which answers a PUT with 501 today and never shows
it to `intercept`. S3 changes three things there:

- It takes a PUT like its other requests: `bodies` records it, `intercept` may
  answer or hold it, and otherwise it goes on to the real server.
- It also passes on `If-None-Match` and `If-Match`. Without them the server
  would accept a second create of a derived UID.
- Once `serving` has ended, it closes a kept-open connection at its next request
  and answers nothing. Today such a connection is still served, which only the
  501 hid: with a PUT let through,
  `test_a_write_to_an_unreachable_server_is_a_store_error` creates its task on a
  "stopped" proxy. That test itself does not change.

`test_an_update_whose_put_fails_is_a_store_error` relied on the 501. It now
scripts the refusal through `intercept`, for the body with the task only. The
reads still go through, and it still asserts that the error names the PUT. A
trial of these changes on a scratch copy passed `tests/store`, `tests/state`,
`tests/sources` and `tests/test_startup.py` on Radicale.

To hold only the reactor's write, a test's `intercept` picks out the body that
contains `BEGIN:VTODO`. No read has that, so the polls go on.

Acceptance criteria:

1. The dishwasher example [6.2], with calcify polling every second: "Start"
   creates itself and "Empty", which goes in another list, due in 4 hours, with
   an alarm and a fixed assignee. Start is completed by a direct write. The
   server then holds one open instance of each, both with `X-CALCIFY-PREV`.
   Empty has `X-CALCIFY-ASSIGNEE`, a `DUE` 4 hours after the `COMPLETED` time,
   and a `VALARM`.
2. After that, a direct edit of the completed instance and a further one-off
   task, once the one-off has arrived, leave the same instances on the server.
3. Completing through the API creates the follow-up without waiting for a poll:
   it is on the server within 5 seconds with a poll interval of 60.
4. An instance completed by a direct write while calcify is stopped gets its
   follow-up after a start, once. A further restart creates nothing more.
5. The follow-up's due day is a day in the config's timezone, in a test where it
   differs from the UTC day.
6. With the PUT of a follow-up held in the proxy, stopping calcify ends it
   cleanly: exit as in the other stop tests, and no traceback in the log. The
   test waits until the PUT is held before it sends the signal.
7. After the lifespan ends, no reactor runs and the database is closed, also
   when the lifespan ends while the reactor waits to be started again.
8. When the first `load` of the checkpoint raises, the app starts and serves,
   the error is logged with a traceback, and after the delay (shortened in the
   test) a completion is handled: its follow-up is on the server.
9. The README's Status paragraph says that completing an instance runs its
   template's actions, and that un-completing and template edits do not reach
   other instances yet.
10. `uv run pytest phase_tests` passes with the phase 3 marker in place. Run
    once with `--runxfail`, the phase 3 test gets through step 5 and stops at
    step 6, which needs E3.6. S3 owns an earlier stop that calcify causes.
11. Through the proxy, a second store's `create` of a UID that the server has is
    a `Conflict`, and the first task is unchanged. This is a test in
    `tests/store/test_write.py`, and it fails if the proxy drops
    `If-None-Match`. An `update` made there after another client's change
    between its read and its PUT is a `Conflict` too, which pins `If-Match`.
12. `test_an_update_whose_put_fails_is_a_store_error` scripts its refusal and
    still asserts a `StoreError` that starts with `PUT `. Every other existing
    test that uses the proxy or the stand-in passes unchanged.

The Stalwart end gates apply to S3.

## 6. Choices made here

- **An Update that assigns a member who is gone leaves the assignee.** The phase
  plan settles this only for a Create, where nobody is the natural default. An
  open instance already has an assignee, and clearing it would take the chore
  from someone who is still there.
- **A waiting Create uses the created template as it is at the retry.** The
  trigger keeps the actions it started with, as the phase plan says. That is
  about the actions, not about the fields of what they create.
- **An Update reaches the instances open when it was asked for.** One created
  between a failed try and its retry is left alone.
- **A reactor that can't start is tried again and does not stop calcify.** The
  household can still see and complete its tasks, and the catch-up makes up for
  the wait. Stopping the process would need something outside to start it again,
  and deployment is not planned yet.

## 7. Handed to later epics

- **E3.6** keeps the ETags. It has to record them where the writes are made: a
  Create's from the stored task, and an Update's only if the instance was still
  at the kept ETag. A Create that ends in "held already" or `Conflict` gives no
  ETag, so that follow-up is kept on un-completing. The test proxy still takes
  no DELETE, so a test that holds or passes one through it has to add that.
- **E3.7** can share the rule that an instance with no due date gets no alarm.
- **E3.10** tests a stop exactly between a trigger's two writes on a real
  server. S1's criterion 15 covers it in memory.

## 8. Findings on the first version

| Finding | Handled |
| --- | --- |
| S3's tests need the test proxy to take a PUT, but no file in S3's list can give it that | Accepted. `tests/support/stand_in.py` and `tests/store/test_write.py` are in S3's files. The proxy takes a PUT and passes on `If-None-Match` and `If-Match`, and the store test scripts its refusal (section 5, criteria 6, 11 and 12). A trial showed a second test that relied on the 501, the one for an unreachable server. Closing connections once the proxy has stopped keeps that test as it is |
| S1 swallows every `Conflict` from `create` as "done already", but the store also raises it for a 404 | Accepted, without a change to the store. The step still ends, with a warning that names the derived UID and the list. Section 3 says that a `Conflict` does not prove the task exists, and criterion 11 tests both cases |
