# Phase 4: Overdue, history and faster change notices

Phase epic: `calcify-yjc`. Date: 2026-12-30. Third version, revised for the
refute findings in section 5.

This plan covers the phase only. It fixes the contract the lanes share, the
phase test, and the order of the epics. Each epic gets its own plan in this
folder when it starts. It ranks below the
[design](../../design/2026-11-21-caldav-storage.md); numbers in brackets are
design sections. The breakdown is
[here](../../design/2026-12-29-implementation-breakdown.md).

What phase 4 adds: a member can postpone or skip a task and read the history of
a chore, and on Stalwart a change made in another client reaches calcify within
seconds instead of at the next poll.

## 1. Contract

The Domain lane owns the contract. There is no contract epic in this phase, so
it is one light-track story directly under `calcify-yjc`, unit `contract`
(1.7). Only the Domain lane changes `calcify.model`.

### 1.1 Model types

`Task`, `Template` and `Change` do not change. Two types do:

| Type | Change |
| --- | --- |
| `CalDavConfig` | Gains `jmap_url: str \| None = None`: the URL of the server's JMAP session resource. `None` means no push |
| `TaskWriter` | Gains `async def sync(self) -> None`, which brings the copy up to date after a refused write. `State` has it already. E4.2 adds it to the port, because only skip needs it (1.4) |

Two pure functions join `calcify.model`. Each is written by the epic named, not
by the contract story:

```python
def postponed(task: Task, due: DueDate, timezone: ZoneInfo) -> Task: ...  # E4.1
def next_after_skip(
    instance: Task, template: Template, members: Collection[Member], *, skipped: datetime, timezone: ZoneInfo
) -> Task | None: ...  # E4.2
```

### 1.2 Routes

Every route needs a session, and any member may call it. None takes `If-Match`:
like `/complete`, each applies to the task as it now is.

| Route | Request | Success | Refusals |
| --- | --- | --- | --- |
| `POST /lists/{list}/tasks/{uid}/postpone` | `PostponeRequest`: `due` only, a day or a time with an offset | 200, `WriteResult` | 422 wrong shape. 404. 409 the task is not open. 422 values that can't be written. 502 |
| `POST /lists/{list}/tasks/{uid}/skip` | No body | 200, `WriteResult` of the cancelled task | 404. 409 the task is not open. 422 the next instance can't be made. 502 |
| `GET /lists/{list}/tasks/{uid}/history` | | 200, a list of `Task` | 404 |

- `PostponeRequest.shift_schedule` goes away: postponing never changes the
  template [6.4]. A body that still has it is 422, as is `"due": null`.
- 401 comes first, then the refusals in the order of the table. A `Conflict` is
  409, as on `/complete`, except one from creating skip's next instance, which
  1.4 settles.

### 1.3 Postpone (E4.1)

- Any open task can be postponed: overdue or not, instance or one-off, with or
  without a due date. Any new date is taken, an earlier one included.
- The template is not touched, and nothing new is needed for the next due date:
  `next_due` already starts from the later of the completion and the instance's
  own due date. So on a calendar schedule the next instance falls on the first
  point after the postponed date [6.4]. E4.1 tests that.
- The alarm is relative to the due date, so it moves along.
- **The start date moves too.** Other clients may write a start equal to the
  due date, and the codec refuses a start that is after the due date or that is
  a day when the due date is a time.
  - The start moves by as many days as the due date does.
  - If the result can't stand beside the new due date, or there was no old due
    date to measure from and the start doesn't fit, the start becomes the new
    due date.
- A postponed follow-up counts as touched, so un-completing keeps it [6.7].

### 1.4 Skip (E4.2)

**The next instance.** Repetition is a Create that points at its own template
[6.1]. So a skipped instance's next instance is what the first such action in
the template's `on_completed` would create if the task were completed now: its
list, its assignee rule and its due rule, with the skipped task as `prev_uid`.
The template's other actions do not run.

- With a due rule of "the template's schedule", that is `next_due` with the
  time of the skip and the due date of the skipped task: on a calendar schedule
  the first point after both, and on an after-completion schedule one interval
  from now.
- `next_after_skip` returns `None` for a template with no such action, such as
  "Empty dishwasher" [6.2]. Skipping then only cancels. So does skipping a
  one-off task, or an instance whose template is deleted, which acts as a
  one-off [3.1].

**The writes, in this order [5.7].**

1. The task must be held and open: 404 or 409, and nothing is written.
2. Create the next instance. Its UID is a UUIDv5, in a namespace of its own, of
   the skipped task's UID, so there is one per skipped task however often the
   call is repeated. If the copy already holds that UID in any list, open or
   finished, this step is done. If the create raises `Conflict`, see below.
3. Cancel the task, with `if_match=None`. This happens only once the next
   instance is known to exist, or there is none to make.

**A `Conflict` from the create does not prove that the next instance exists.**
The store raises it when the server has the UID, and also for a 404, which a
server may answer when the list was deleted there and the copy is a poll behind.
The reactor accepts that doubt, because its task is already completed. Skip
still has its cancelling write to make, so it finds out first: it calls
`TaskWriter.sync` once, which looks up the lists again and syncs each, and then
reads the copy.

| After the sync | Answer |
| --- | --- |
| A list holds the UID, open or finished | Step 2 is done. Go on to step 3 |
| No list holds it, and the target list is gone | 422. The task stays open |
| No list holds it, and the target list is still held, for example because the sync failed | 502, as for a `StoreError`. The task stays open, and skip can be called again |

The sync needs no answer of its own: a pass that fails is logged and keeps the
old copy, which leads to the last row.

**When a write fails.**

- If the next instance can't be made (its list is gone, its values can't be
  written, or its due date is past the last year), the answer is 422 and the
  task stays open.
- A `StoreError` is 502. Calling skip again finishes the job.
- If step 3 finds the task finished or gone, another client got there first.
  The copy can be a poll behind, so this is a real case. The instance made in
  step 2 by this call is deleted with the ETag it was written at, and the
  answer is 409 or 404. Otherwise a chore completed on a phone and skipped in
  calcify would come back twice.

The API route makes these writes through `TaskWriter`. It does not call the
reactor [8], and the reactor does nothing for a cancelled instance (phase 3,
1.4).

**A schedule edit after a skip.** A schedule edit works out the due dates of
open instances again [6.6]. Phase 3 (1.4) counts from the predecessor only if
it is completed, and otherwise calls `first_due` with today. After a skip that
would bring the skipped date back. E4.2 replaces the rule for this case:

- An instance whose predecessor is cancelled is due by `next_due`, with the
  time of the edit in place of the completion time, and with the predecessor's
  due date if it is an instance of the same template.
- On a calendar schedule that is the first point after both today and the
  skipped due day. For example, today is 2035-01-01, the instance due Tuesday
  2035-01-02 is skipped, and the pattern becomes `BYDAY=TU,FR`: the next
  instance moves to Friday 2035-01-05, not back to 2035-01-02.
- On an after-completion schedule it is one new interval from the edit, because
  the time of the skip is not recorded (section 4).
- A predecessor that is not held, is open again, or is completed without a
  completion time still means `first_due` with today.

The change is in `TaskActions._due_again` in
`src/calcify/reactor/actions.py`. `tests/reactor/test_template_edits.py` pins
the old rule in the `cancelled` case of
`test_without_a_completion_the_new_schedule_counts_from_today`. E4.2 takes that
case out and adds tests of the new rule for both kinds of schedule.

### 1.5 History (E4.3)

- The answer is the chain found by following `prev_uid` from the named task,
  newest first [6.5, 7.3]. The named task is not in it. A task with no
  predecessor gives an empty list.
- The walk follows every predecessor, whichever template it belongs to and
  whichever list it is in [4.2, 5.5].
- Only completed and cancelled instances are listed [6.5]. A predecessor that
  is open again is left out, and the walk goes on past it.
- A UID held in several lists means the one in the list of the task that names
  it, else the first in the order of the copy.
- The walk ends at a predecessor the copy doesn't hold, and at a task it has
  already visited, since another client could write a loop.
- The named task may be open or finished.
- It reads only the local copy. E4.3 adds `reader: TaskReader` to the api's
  `Context`, and `calcify.app` passes the state.

### 1.6 Events and JMAP push

**Events.** No new event and no new shape.

| Call | Sends |
| --- | --- |
| Postpone | `task.upserted` |
| Skip | `task.upserted` for the next instance, if there is one, then `task.removed` with reason `skipped` |

**The push source (E4.4).** A second `ChangeSource` in `calcify.sources`. The
interface does not change. With `jmap_url` set, `calcify.app` runs it beside
`Polling`, and both call `State.sync`, which already runs one pass at a time.

- It reads the session resource with the CalDAV user name and password, then
  holds open the event stream for the types `Calendar` and `CalendarEvent`, so
  that a new or renamed list is noticed too.
- It sends the credentials only to the origin of `jmap_url`: it takes the path
  and query of the session's `eventSourceUrl` and ignores its host. Stalwart
  builds that host from its configured name, which need not be the one calcify
  reaches it on.
- It syncs each time the stream opens, the first time included, because
  anything may have changed while it was closed. Then it syncs on every `state`
  event. Announcements that arrive during a sync lead to one more sync, not one
  each.
- It asks for a ping every 30 seconds, the shortest Stalwart gives. A stream
  that is silent for longer than two pings is dead.
- When a stream ends, is dead or can't be opened, the source logs it, waits and
  connects again. The wait is 1 second at first and doubles each time, up to 60
  seconds.
- **The wait goes back to 1 second only after a stream has proved healthy**: a
  ping or a `state` event has arrived on it 60 seconds or more after it opened.
  Opening is not proof, and neither is an early event. So a stream that opens
  and ends at once, every time, leads to one sync a minute, not to a sync every
  second.
- It never stops calcify, and a sync that raises does not end it.

**When something fails, polling is quick again (E4.4).** `State.sync` does not
raise when a list can't be synced, and the reactor tries waiting steps again
only at a `SyncFinished`. With only the slow poll, one failure could then wait
300 seconds. So with `jmap_url` set, `Polling` uses the shorter of 45 seconds
and `poll_interval_seconds` for as long as any of these holds:

- the last sync pass was incomplete, or raised;
- a step of the reactor is waiting to be tried again;
- no event stream is open that has proved healthy, so announcements can't be
  relied on yet. After each connection this costs a poll or two.

This must also cut short a slow wait that has already begun: `Polling` checks at
every short interval whether a sync is due. After a failure, the next sync
starts no later than it does today. Without `jmap_url` nothing changes.

`State`, `Reactor` and the push source each expose their one fact as a read-only
property, and `calcify.app` hands `Polling` one function that combines them. So
`calcify.sources` still imports neither `state` nor `reactor` [8].

**Giving up counts time, not only passes (E4.4).** The reactor drops a waiting
step after 10 complete passes (phase 3, 1.5), which meant 10 polls. A burst of
announcements can make 10 passes in seconds. So a failed try counts only if its
pass began at least 30 seconds after the last pass that counted for that step,
by `SyncFinished.began`. Steps are still tried at every pass. A step is then
given up after 4.5 minutes at the earliest, and with polls 30 seconds or more
apart nothing changes.

**Config.** Two keys in `[caldav]`:

| Key | Meaning |
| --- | --- |
| `jmap_url` | New, optional: an http or https URL such as `https://mail.example/.well-known/jmap`. Push is on when it is set |
| `poll_interval_seconds` | Used as given. Left out, it is 45 without `jmap_url` and 300 with it, which is the slow poll [3]. With `jmap_url` it is the interval while all is well |

**What Stalwart does.** Checked for this plan on 2026-12-30 with a throwaway
script against the v1.2.2 container the tests use:

| Check | Result |
| --- | --- |
| A task written over CalDAV is announced on the account's stream | Yes, as `CalendarEvent`, at once |
| A new task list is announced | Yes, as `Calendar` |
| An app password works on the event stream and for CalDAV writes | Yes |
| calcify's account shares a list with another account, which writes to it | Announced to calcify's account |
| Another account owns the list and shares it with calcify's account | **Not announced** to calcify's account, not even on a stream opened after the sharing |

Calcify uses one account for the household [6.3], so "a change in a shared list
reaches each member" means that calcify's account hears of it and every open
`/events` stream then gets it. That works for the lists calcify's account owns.
For a list that another account owns, the slow poll is what notices, within
`poll_interval_seconds`. E4.4 says so in the README beside the new key, so that
a household with such lists can keep the poll short.

### 1.7 The contract story

One light-track story, types and shapes only:

- `PostponeRequest` without `shift_schedule`. The handlers stay stubs, and
  `tests/test_api_stubs.py` and the handler's docstring follow.
- `CalDavConfig.jmap_url` and the loading of the two config keys. The key does
  nothing until E4.4, which also documents it.

It touches `src/calcify/model/config.py`, `src/calcify/config.py`,
`src/calcify/api/schemas.py`, `src/calcify/api/tasks.py` (one docstring) and
`tests/`.

## 2. Phase test

`phase_tests/test_phase_4.py`, in the `phase_tests` suite. Run it with:

```bash
uv run pytest phase_tests/test_phase_4.py --caldav-server=stalwart --runxfail
```

The gate needs Stalwart, and so Docker: on Radicale, which has no JMAP, the
second test is skipped. It starts the CalDAV server, the identity provider and
calcify, and drives calcify only over HTTP. It never imports `calcify`. Direct
CalDAV requests stand in for another client. The rules of the earlier phase
tests hold: an `AssertionError` only for what calcify did, and in the first
test nothing that only one server does.

### 2.1 `test_postpone_skip_and_history` (both servers)

**Set-up.** Task lists `home` and `kitchen`. Two people, A (`dana`) and B
(`sam`), each with an open `/events` stream. The household's timezone is
`America/Los_Angeles`, and calcify polls every 15 seconds. "Both" means both
streams. What follows an API call arrives within 5 seconds of the response, and
what follows a direct write within 20.

1. **A chore.** A creates "Bins out" in `home`: `FREQ=WEEKLY;BYDAY=TU` starting
   on 2035-01-02, a Tuesday, with one action that creates itself in `kitchen`
   with the rotation A, B. A starts it assigned to A. The instance T1 is in
   `home`, due 2035-01-02.
2. **Postpone.** B postpones T1 to 2035-01-10, past the next point: 200. Both
   get `task.upserted` with that due date and the returned ETag. The object on
   the server has the new `DUE`. A body with `shift_schedule` is 422.
3. **The schedule did not move.** A completes T1. Both get `task.removed`, then
   T2 in `kitchen`, due 2035-01-16, the first Tuesday after the postponed date,
   and assigned to B. As each event is the next one on the stream, this also
   shows that no template event was sent.
4. **Skip.** A skips T2: 200 with T2's new ETag. Both get `task.upserted` for
   T3, due 2035-01-23, assigned to A, with T2 as `prev_uid`, and then
   `task.removed` for T2 with reason `skipped`. On the server T2 has
   `STATUS:CANCELLED`. Skipping or postponing T2 again is 409, and the server
   holds one task that names T2.
5. **Skip a one-off.** A creates a one-off task and skips it. After its
   `task.upserted`, both get only `task.removed` with reason `skipped`.
6. **Complete it elsewhere.** T3 is completed by a direct write. Both get
   `task.removed`, which also shows that step 5 sent nothing more, and then T4,
   due 2035-01-30 and assigned to B.
7. **History.** The history of T4 is T3, T2, T1, with the statuses completed,
   cancelled and completed and the lists `kitchen`, `kitchen` and `home`. The
   history of T1 is empty. An unknown UID is 404.
8. **Restart.** calcify is stopped and started. The snapshot's open tasks are
   T4 alone, and the history of T4 is the same as in step 7.
9. **What the server holds.** Read directly, the two lists hold exactly T1 to
   T4 and the one-off, each with the status the steps left.

### 2.2 `test_jmap_push` (Stalwart only)

calcify runs with `jmap_url` set and a poll interval of 300 seconds. calcify's
account owns the list `home` and shares it with a second account over WebDAV
ACL. A and B have open streams.

**Changed on 2026-12-31, agreed with Dan (calcify-0fv).** The test first proved
push by timing: it waited 20 seconds, then needed four changes to arrive within
10 seconds each. It now observes the cause instead, through `GET /status`
(design 7.3), and has no fixed wait.

**Why it can't pass without push.** Before each step the test reads the count
of finished sync passes from `/status`. It makes the step's direct write, waits
for the event on both streams, and reads `/status` again. The step passes only
if a sync pass whose cause is an announcement finished in between. A change
that a poll or a stream opening delivered fails the step, and the failure names
the cause it saw. A wait for an event has a timeout, which only bounds a
failure: nothing is proved by how long anything took.

`GET /status` needs a session and returns the count of finished sync passes;
the last pass, with when it began, whether it was complete and its cause; and
the push stream's state, connected and proved healthy, or nothing when
`jmap_url` is not set. Each change source says its own cause when it asks for a
sync.

1. calcify's own account adds a task by a direct write. Both get
   `task.upserted`.
2. The second account edits that task by a direct write. Both get
   `task.upserted` with the new title.
3. The second account completes it. Both get `task.removed` with reason
   `completed`.
4. calcify's own account makes a new task list. Both get `list.upserted`.

### 2.3 Failing until the phase is done

Each test has its own `xfail(strict=True, raises=AssertionError)` marker, so
each is finished by one epic:

- The first fails at step 2 while postpone is a stub. **E4.2's last story
  removes its marker**, because E4.2 merges after E4.1 and E4.3.
- The second fails at step 1, waiting for an event. **E4.4's last story removes
  its marker.**

Both are the same agreed exception to lane ownership as in earlier phases.

**The stories** (unit `phase-test`, two full-track stories, S2 stacked on S1):

- **S1** writes `test_postpone_skip_and_history`. It also moves the helpers of
  `test_phase_3.py` that phase 4 needs into `phase_tests/calcify_client.py`, so
  there is no second copy. Phase 3's steps do not change.
- **S2** writes `test_jmap_push`, with the support helpers for sharing a list
  over WebDAV ACL and for reading a JMAP event stream, and an optional
  `jmap_url` in `write_config`. It also adds to `tests/test_caldav_premises.py`
  what the test rests on, for Stalwart only: a direct write by the owner, and
  one by an account the list is shared with, are each announced on the owner's
  event stream. The marker would hide a server that stops doing this.

S1 can merge while S2 is still being worked on. E4.2 and E4.4 wait on the whole
unit, because units, not stories, are what other units can wait on.

## 3. Epics, lanes and order

| Unit | Lane | Waits on | Why |
| --- | --- | --- | --- |
| Contract (`contract`) | Domain | Nothing | Fixes the postpone body and the config key the others use |
| Phase test (`phase-test`) | Ops | Contract | Sends the contract's postpone body and writes its config key |
| E4.1 Postpone (`calcify-yjc.1`) | Domain | Contract | First in its lane, and needs nothing else |
| E4.3 History (`calcify-yjc.3`) | Server | Contract | Only reads the local copy. It tests its chains with tasks it writes itself, so it needs neither postpone nor skip |
| E4.2 Skip (`calcify-yjc.2`) | Domain | Contract, phase test, E4.1, E4.3 | Next in its lane. It comes after E4.3 so that one epic is known to finish the first test and remove its marker, and so that the two don't both edit the api and its context at once |
| E4.4 JMAP push source (`calcify-zul.1`) | Storage | Contract, phase test, E4.3 | Removes the second test's marker, and builds on the announcements the premise tests prove. It comes after E4.3 because both edit `_lifespan` in `src/calcify/app.py` |

Run order: the contract; then the phase test, E4.1 and E4.3 together; then E4.2
and E4.4 together.

E4.2 and E4.4 run side by side and both touch `calcify.reactor`, in different
files: E4.2 edits `actions.py`, and E4.4 edits `steps.py` and `reactor.py`.
Both edit `phase_tests/test_phase_4.py`, each only to remove its own marker.
E4.2 should not need `app.py`: with E4.3's `reader`, and `sync` on the writer
that is there already, the api's `Context` holds all that skip uses.

Notes that bind the epic plans:

- **E4.1 and E4.2** are in the Domain lane but include their routes in
  `src/calcify/api/`, as the breakdown says ("Domain, Server"). E4.1 and E4.3
  each replace one stub in `api/tasks.py` and one case in
  `tests/test_api_stubs.py`, and touch nothing else in common.
- **E4.2** shares the working out of an action's due date, list and assignee
  with `calcify.reactor.actions` instead of writing it twice: what both use
  moves to `calcify.model`. The derived UIDs of phase 3 must not change. It
  tests a skip that races a completion made in another client, and a skip
  repeated after a stop between its two writes. It also owns the rule for a
  schedule edit after a skip (1.4), with the pinned test and the new ones. It
  tests each outcome of a `Conflict` from the create (1.4):
  - the server has the UID and the copy doesn't: 200, the task is cancelled, and
    there is still one next instance;
  - the `Conflict` stands for a 404 and the sync finds the target list gone:
    422, the task is open on the server, and no `task.removed` is sent;
  - the `Conflict` stands for a 404 and the sync fails, or finds the list but
    not the UID: 502 and the task is open. Skipping again once the server
    recovers creates the next instance and cancels the task.
- **E4.4** wires its source into `calcify.app` and changes when the reactor
  gives up (1.6), both agreed exceptions to lane ownership. Tests of giving up
  that run passes back to back need a clock they can move. It documents both
  config keys in the README. Its tests cover:
  - a push-triggered sync that fails once: the change arrives after the short
    interval, not the slow one;
  - a follow-up whose create fails once in a push-triggered pass, and a
    template edit whose write fails once: each is retried after the short
    interval;
  - a burst of more than 10 complete passes within 30 seconds, which does not
    use up a waiting step's tries;
  - an app password for both CalDAV and the event stream, on Stalwart;
  - a change made while the stream was down, which arrives when it reconnects;
  - a stream that goes silent, and a server that refuses it;
  - a server that accepts the stream and closes it at once, every time, both
    with and without a `state` event first. On a clock the test moves, the
    source connects at most 15 times in the first ten minutes, and syncs at most
    once for each opening and once for each event;
  - a stream that has proved healthy and then ends: the source connects again
    after 1 second;
  - a server whose push never works: calcify still starts and serves, and polls
    at the short interval.

## 4. Choices the design leaves open

None changes a sentence of the design.

- **Which chores have a next instance.** Design 6.4 says that skip creates "the
  template's next instance". This plan reads that with 6.1: only a template
  that creates itself repeats. Otherwise "Empty dishwasher" could never be
  skipped away, since each skip would make another.
- **Skipping early.** An after-completion chore that is skipped before it is
  due comes back one interval from the skip, not from its old due date.
- **Postponing a task with no due date** gives it one. Refusing it would need a
  rule and protect nobody.
- **Un-completing past a skip.** If S1 was completed, its follow-up S2 was
  skipped and S1 is then un-completed, S2 and the instance made by the skip
  both stay. S2 was changed by a person, which 6.7 already keeps.
- **When something was skipped** is not recorded, because a cancelled `VTODO`
  has no native field for it. History shows the due date.
- **Editing a schedule after a skip** (1.4) counts from the edit, since the
  time of the skip is unknown. An after-completion chore edited days after the
  skip therefore comes back that much later than an exact rule would give. A
  calendar chore skipped earlier and edited on one of its new days starts from
  the next one. Both are better than a chore that returns the day it was
  skipped, and a person can postpone it to any date.
- **Giving up on a write** takes at least 4.5 minutes, however many passes push
  causes (1.6). This changes phase 3's rule (1.5) only for passes that are less
  than 30 seconds apart.
- **Design section 11, risk 5** still lists the app password and shared lists
  as untested. The table in 1.6 answers both. Writing that into the design is
  left to E0.4 (`calcify-3xr.4`), whose job it is.

## 5. Refute findings and how each was handled

All six were accepted. None changes the design. The first two are from the
second round.

| Finding | Handled |
| --- | --- |
| Skip treats every create `Conflict` as done, so it can cancel a chore with no next instance | Fixed. In 1.4 a `Conflict` leads to one sync, and only a UID that the copy then holds counts as done. Otherwise the task stays open: 422 if the target list is gone, 502 if the UID can't be confirmed. `TaskWriter` gains `sync` for this (1.1). E4.2 tests all three outcomes (section 3) |
| The push source's reconnect wait has no reset rule, so a broken stream can become fast polling and still pass `test_jmap_push` | Fixed. In 1.6 the wait is reset only by an event 60 seconds or more after the stream opened, and quick polling goes on until then. That is stricter than "has delivered an event", because a stream could send one and close every time. 2.2 now counts the syncs on open, and step 1 waits 20 seconds so that they can't carry the test. E4.4 tests a server that closes each stream at once, with a bound on connections and syncs (section 3) |
| A schedule edit after a skip brings the skipped date back, and no epic owns it | Fixed. 1.4 has a rule for a cancelled predecessor, for both kinds of schedule. E4.2 owns the change to `_due_again`, the pinned test and new tests (section 3). Section 4 says what the rule gives up |
| With push on, one failed sync or write can wait 300 seconds | Fixed. While a pass was incomplete, a step waits or no stream has proved healthy, polling goes back to 45 seconds. Tries count towards giving up only when 30 seconds apart, so a burst can't use them up (1.6). E4.4 owns both and tests a push-triggered sync that fails once (section 3) |
| The phase-test story is two independent PRs in one | Split into S1 and S2, stacked (2.3). E4.2 still waits on the whole unit, which 2.3 says |
| E4.4 can run at the same time as E4.3, and both edit `calcify.app` | E4.4 now waits on E4.3, and the claim that it shares no code is gone. Section 3 names the files that E4.2 and E4.4 share |
