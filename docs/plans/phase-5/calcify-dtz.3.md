# E5.3 Task states: epic plan

Epic: `calcify-dtz.3` (lane Domain). Date: 2027-01-01. Second version, revised
for the refute findings in section 6.

This epic makes an open task to do, in progress or blocked [4.2, 6.10], makes a
skip return the instance it created, and lets a member take a skip back [6.4,
7.2]. Numbers in brackets are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
and the [phase plan](README.md), whose 1.1 to 1.4 and 1.8 are the contract. The
files in `docs/decisions/phase-5/` bind it too. It is planned against `main` at
`b1f8bd3`, which has the contract and the phase test.

## 1. Stories

Each is stacked on the one before it. All are on the full track, as Dan asked
for this phase.

| Key | Story | Track |
| --- | --- | --- |
| S1 | Read and write a task's state and blocked reason | full |
| S2 | Start, block and unblock a task through the API | full |
| S3 | Return the next instance from a skip | full |
| S4 | Keep written ETags where the API can use them too | full |
| S5 | Take a skip back | full |

**Files.** Anything else a story needs is a finding for triage.

- S1: in `src/calcify/codec/`, `reading.py`, `writing.py` and `lines.py`;
  `tests/codec/`; `tests/state/test_write_caldav.py`.
- S2: `src/calcify/api/schemas.py` (`TaskPatch`), `src/calcify/api/tasks.py`,
  `tests/test_api_schemas.py`, `tests/test_api_tasks.py`,
  `tests/test_api_tasks_caldav.py`, `README.md`.
- S3: in `src/calcify/api/`, `schemas.py`, `wire.py`, `skip.py` and `tasks.py`;
  `tests/test_api_skip.py`, `tests/test_api_skip_caldav.py`,
  `tests/test_api_shapes.py`; `phase_tests/calcify_client.py`,
  `phase_tests/test_phase_4.py` and `phase_tests/test_phase_5.py`.
- S4: a new `src/calcify/model/kept_etags.py`,
  `src/calcify/reactor/follow_ups.py`, `src/calcify/reactor/actions.py`,
  `src/calcify/app.py`; a new `tests/test_kept_etags.py`,
  `tests/reactor/helpers.py`, `tests/reactor/test_uncomplete.py`,
  `tests/test_api_skip.py` (it builds a `TaskActions`).
- S5: `src/calcify/model/instances.py`, `src/calcify/api/skip.py`, `tasks.py`
  and `context.py`, `src/calcify/app.py`; `tests/conftest.py`,
  `tests/test_instances.py`, `tests/test_api_skip.py`,
  `tests/test_api_skip_caldav.py`, `tests/test_chores.py`; the marker of
  `test_task_states` in `phase_tests/test_phase_5.py`; `README.md`.

Not `calcify.state`, `calcify.store`, `calcify.db`, `reactor/reactor.py` or
`reactor/steps.py`. The codec, `api` and `app.py` are the exceptions the phase
plan agrees (section 3) or that the handing over of the ETags needs (1.4).

E5.2 runs beside this epic and edits `api/schemas.py`, `api/wire.py`, `app.py`
and `README.md` in other places. Whoever merges second keeps both changes.

## 2. How it is built

### 2.1 The codec (S1)

`Task.state` and `Task.blocked_reason` are there, and the wire already hides
them on a finished task. The codec has to read and write them.

**Reading.** `X-CALCIFY-STATE` is read as written, like the other calcify
properties. A value that is not exactly `in-progress` or `blocked` is `None`.
The reason is the first `COMMENT`, unescaped, only if the state is blocked. An
empty one is `None`. The status plays no part: a completed task keeps both in
the model.

**Writing.** A `VTODO` can have several `COMMENT` lines, and today's `edit`
leaves one line of a property or none. So it gains a way to touch only the first
line. What is written depends on the reason the object held, as it is read:

| Held reason | New reason | `COMMENT` lines |
| --- | --- | --- |
| None | Text | A new line before the first one, so that it is the one read. The others stay |
| Text | Other text | The first line is replaced |
| Text | None | The first line is removed |
| Unchanged | | None is touched |

- So a comment that another client left on a task that was not blocked is still
  there after calcify blocks the task with a reason and unblocks it again.
- `X-CALCIFY-STATE` is written like the assignee. An unknown value stays until
  the state changes.
- The codec refuses, with `UnwritableTask`, what it could not read back:
  - A reason on a task whose state is not blocked. This is checked when the state
    **or** the reason changes. So a blocked task with a reason can't be given
    another state while it keeps the reason: the caller has to clear both.
    Otherwise the old `COMMENT` would stay as if another client had written it,
    and would come back as the reason at the next blocking.
  - An empty reason, and one with a control character that iCalendar text can't
    hold. These are checked only when the reason changes, as for the other
    fields. The stricter rule for a reason that a member types is the API's.

### 2.2 The patch (S2)

`TaskPatch` gains `state: TaskState | None` and `blocked_reason: str | None`. A
reason in the body is refused by the schema if it has only whitespace, a control
character (Unicode category `Cc`, so tab, line feed and U+0085 too) or one of
the line breaks U+2028 and U+2029. It is stored as sent.

`_edited` works the two out together, from the held task and the named fields:

1. The state is the one named, or else the one held.
2. The reason is the one named. Else it is the one held if the state is blocked,
   and none if it is not.
3. A reason that is text, with a state that is not blocked, is 422. A `null`
   reason is never refused, as it asks for what is so.

The order of the refusals is the contract's: 404, 412, 409 for a finished task,
then this 422. `UnwritableTask` already answers 422.

`{"state": "blocked"}` on a task that is blocked with a reason keeps the reason,
because a patch changes only what it names.

### 2.3 Skip's answer (S3)

`SkipResult` is `WriteResult` with a required `next: Task | None`. `skip` returns
the cancelled task and the instance that follows it. That is the stored task if
this call created it, or the one the copy holds with its UID, whatever its list
and status. It is `null` for a one-off task, a template that is gone and one that
does not create itself. The task is taken before the cancel, so a change that
arrives during the cancel comes on the stream.

The phase 5 test has a helper `_skip` that checks the answer and the events. It
moves to `phase_tests/calcify_client.py`, takes the list, and phase 4 uses it, so
there is one such helper.

### 2.4 Where the kept ETags live (S4)

Un-completing may delete a follow-up only while it has the ETag calcify last
wrote [6.7]. Today `FollowUps`, in the reactor, holds those ETags. The instance
a skip makes needs the same, written by the API and moved on by the reactor when
an Update or a template edit changes it. So the ETags move to an object both are
given:

```python
class KeptETags:  # calcify.model.kept_etags
    """The ETag calcify last wrote on each instance it made after another one, in memory only."""

    def keep(self, made: Task) -> None: ...
    def move_on(self, written: Task, *, changed_from: ETag) -> None: ...
    def is_untouched(self, task: Task) -> bool: ...
    def forget(self, task: Task) -> None: ...
```

- It is keyed by list and UID, as now, so an instance that was moved to another
  list stays (decision in `phase-3/calcify-skx.6.md`).
- `move_on` changes the ETag only if the one kept is `changed_from`.
  `is_untouched` needs the task to be open and at the kept ETag.
- It is in `calcify.model` because `api` and `reactor` may both use that, it does
  no I/O, and the API may not use the reactor [8]. `calcify.app` makes one and
  hands it to both.
- `FollowUps` keeps which completion each follow-up was made for. The reactor
  deletes only what has one, so un-completing never deletes what a skip made.

S4 changes no behaviour. `TaskActions` takes the object as a required argument.

### 2.5 Unskip (S5)

**Skip** calls `keep` as soon as its create returns, with no `await` between, and
`forget` after it deletes the instance itself. An instance it finds already there
is not kept afresh: a skip that is repeated after its cancel failed still has the
ETag of the first call, and one whose answer was lost has none.

**Unskip**, in `api/skip.py`:

1. Reopens the task through `writer.change` with the `If-Match`. It is
   `WrongStatus` unless the task is cancelled. `COMPLETED` is cleared too, in
   case another client left one.
2. Finds the next instance: the held task with the UID a skip derives, whose
   `prev_uid` is the task. `calcify.model.instances` gives that UID through a
   function that `next_after_skip` uses as well. A follow-up of an earlier
   completion has another UID and is never touched.
3. Deletes it if `is_untouched`, with its ETag, and forgets it.

The rules for step 3 are those of un-completing:

- A `Conflict` may come from calcify's own Update, which won the race for the
  list. So on a `Conflict` step 2 runs again, and the delete is tried again only
  if the instance is untouched at **another** ETag than the one refused. This
  ends, because each round needs one more write of calcify's own.
- An instance that is gone or was changed is left alone, with an info line.
- A `StoreError` leaves it, with a warning. The answer is still 200, as the task
  is open again.
- If the template of the task is gone, nothing is deleted, as for un-completing
  (E3.6, criterion 16). The template is looked up before the reopening, so that
  a database fault changes nothing.

**One at a time.** Without a lock, a skip that arrives between the two writes of
an unskip finds the next instance held, makes none and cancels the task. The
unskip then deletes that instance, and the chore is stopped. So skip and unskip
both hold one `asyncio.Lock` from their first read to their last write. It is a
field of `Context`, `skipping`, with a default factory, like `stopping`. One lock
for the whole household is enough: these are rare clicks, and each holds it for a
few requests.

The lock changes what two skips at once do. The second now waits before it reads
anything, so it finds the task cancelled and never asks for a create. Two things
follow:

- The comment in `skip` about having no `await` between the create and the cancel
  describes a race that is gone. It goes too.
- `test_two_skips_at_once_make_one_next_instance` waits for that second create
  while the first is held, so it would time out. It is rewritten (criterion 20).
  The lock is not made narrower to keep it as it is, and the test is not dropped.

**How tests see a call wait.** They put their own lock in `Context.skipping`: a
subclass of `asyncio.Lock`, in `tests/test_api_skip.py`, whose `acquire` records
that it was asked for and then calls the real one. Nothing is awaited between the
two, so once the test sees the second request, that call has the lock or is in
its queue. The test holds the first call's write in the store, sends the second
call, waits for its request, checks that the lock is held and that the second
has written nothing, and only then lets the write go. So the calls are shown to
overlap with no sleep and no private attribute. Criteria 14, 15 and 20 use it.

**A skip after an unskip.** The UID of the next instance comes from the skipped
task alone, so every skip of T has the same N. If N was deleted, it is made
again. If N is held, in any status, nothing is made, as now. Section 4 has the
limit that follows from this.

`Context` gains the `KeptETags` as a required field, so that nobody can forget
to share it.

The stream needs no work. A reopened task is `task.upserted`, the delete is
`task.removed` with the reason `deleted`, and the local copy publishes them in
the order written. The reactor ignores a cancelled task that is reopened.

## 3. The stories

### S1. Read and write a task's state and blocked reason

**Reading**

1. `in-progress` and `blocked` read as those states, no property as `None`.
   `waiting`, `BLOCKED` and an empty value read as `None` too.
2. A blocked task with `COMMENT:Waiting for a part\, due Friday` and a second
   `COMMENT` has the first as its reason, with a plain comma. One with an empty
   first `COMMENT`, or with none, has no reason.
3. A task in progress, one with no state and one with an unknown state have no
   reason, whatever `COMMENT` they hold.
4. A completed and a cancelled task keep the state and the reason in the model.

**Writing.** Every criterion compares the whole text. Only the lines named, and
the stamps every edit writes, differ.

5. Setting each state on a task with none adds one `X-CALCIFY-STATE` line.
   Another state replaces it. `None` removes it. `STATUS` is not touched, also
   when it is `IN-PROCESS`.
6. An unknown state survives an edit of the title, and is replaced when a state
   is set.
7. Each row of the table in 2.1, on objects with no, one and two `COMMENT` lines
   where the row allows it, one of them folded and one with a parameter. What is
   written reads back as the reason asked for.
8. Blocking with a reason and then unblocking a task that had two comments of
   another client gives both back, in their order.
9. Blocking without a reason a task that has a comment writes no `COMMENT`, and
   the comment then reads as the reason.
10. Removing the reason of a task that stays blocked and has a second comment
    removes the first. The second then reads as the reason.
11. Completing, reopening and cancelling a blocked task touch neither property.
12. `create` writes both properties, and the result reads back equal.
13. `UnwritableTask`, from `create` and from `update`: a reason with no state and
    with in progress, an empty reason, and a reason with U+0007. From `update`
    also when only the state changes: a task blocked with a reason is given no
    state, or in progress, and keeps its reason. With the reason cleared as well,
    both are written. An edit of the title alone still works on an object whose
    comment another client wrote with such a character.
14. On the CalDAV test server, through the local copy: a task with two comments
    is blocked with a reason that has a comma, a semicolon and a backslash. The
    task returned and the one a fresh load gives have that reason. Unblocked, the
    server holds the two comments in their order and no `X-CALCIFY-STATE`. This
    also shows that the server keeps the order of the lines.

### S2. Start, block and unblock a task through the API

1. Each row of the table in the phase plan's 1.4 works, from each of the three
   states: the store holds the state and reason asked for, no other field
   changes, and the answer has the new ETag.
2. Leaving blocked, to in progress and to to do, removes the reason though the
   patch does not name it.
3. `{"state": "blocked"}` on a task blocked with a reason writes nothing and
   keeps the reason.
4. A patch of the title alone, on a blocked task, keeps the state and the reason.
5. A reason with no state named is 200 on a blocked task, and 422 on one to do
   and on one in progress. With `state` `null` or `in-progress` it is 422 on any
   task. The task is not changed.
6. `{"blocked_reason": null}` is 200 on a task in any state, and writes nothing
   if there is no reason. So is `{"state": null, "blocked_reason": null}`.
7. 422 before the task is looked up: an unknown state, an empty string as state,
   and a reason that is empty, only spaces, or holds a line feed, a carriage
   return, a tab, U+0000, U+007F, U+0085 or U+2028. A reason with a comma,
   accents and an emoji, and spaces around it, is stored as sent.
8. The order of refusals, each with a reason on a task that is not blocked: an
   unknown task is 404, a stale ETag 412, a completed and a cancelled task 409.
9. One patch can change the title, the assignee and the state together. If the
   assignee is unknown or the reason is refused, nothing is changed.
10. A subscriber gets `task.upserted` with the state and the reason. Once the
    task is completed, its entry in `GET .../history` of a later instance has
    both `null`. Reopened, `task.upserted` has them as they were.
11. On the CalDAV test server: blocking, completing, reopening and unblocking a
    task through the API. The server has `X-CALCIFY-STATE:blocked` and the
    `COMMENT` up to the unblocking, and neither after it. Lines calcify doesn't
    model stay.
12. The README's Status paragraph says that a task can be started, blocked and
    unblocked with `PATCH`.

### S3. Return the next instance from a skip

1. A skip of T, an instance of a template that creates itself, answers exactly
   `list_id`, `uid` and `etag` of the cancelled T, and `next`. That equals the
   next instance as the store holds it, ETag included, and as `task.upserted`
   has it. That holds too when the action puts it in another list.
2. `next` is there and `null` for a one-off task, a task whose template is gone,
   and one whose template creates only another one.
3. The first skip made the next instance and its cancel failed. The repeated
   skip has that instance as `next`, also when another client renamed it or
   completed it in between, with its title and status as they then are.
4. The refusals, the writes and their order are as before: the existing tests of
   skip pass with no change except in what they expect of the answer.
5. The OpenAPI schema gives `SkipResult` for the route. Its `next` is required
   and may be `null`, and its other fields are those of `WriteResult`.
6. On the CalDAV test server, the ETag of `next` is the server's.
7. `phase_tests` have one helper that skips and checks the answer and the
   events. Phase 4 uses it for T2, and checks `next` is `null` for its one-off
   task. Phase 4 passes. `uv run pytest phase_tests/test_phase_5.py --runxfail
   -k task_states` gets through step 5 and stops at step 6, which needs S5.

### S4. Keep written ETags where the API can use them too

1. `KeptETags`: an open task at the kept ETag is untouched. One that is
   completed or cancelled, one at another ETag, one in another list with the
   same UID and ETag, and one never kept are not.
2. `move_on` from the kept ETag makes the task untouched at the new one, and no
   longer at the old. From any other ETag it changes nothing. For a task never
   kept it keeps nothing.
3. After `forget` the task is not untouched. Forgetting one never kept does
   nothing. Keeping a UID again replaces its ETag.
4. The existing tests in `tests/reactor/` pass with no change except for the
   argument, which `helpers.py` passes.
5. An instance that is kept but was not made by a completion, with the completed
   instance as its `prev_uid`, stays when that one is un-completed. An Update and
   a template edit that change it move its ETag on, so it is still untouched.
   After a change by another client and then an Update it is not.
6. `calcify.model.kept_etags` imports nothing outside `calcify.model`. Nothing in
   `calcify.api` imports `calcify.reactor`.

### S5. Take a skip back

T is an instance of a template that creates itself, and N is the instance its
skip made.

**What it does**

1. Unskip with the ETag of the skip's answer is 200 with a `WriteResult` of T.
   T is open and otherwise as it was before the skip, state, reason, due date and
   assignee included. N is gone. The writes are the update, then the delete.
2. A subscriber gets `task.upserted` for T, then `task.removed` for N with the
   reason `deleted`, and nothing else. Nothing else happens either while a
   reactor runs.
3. The same when N is in another list than T.
4. A one-off task, an instance whose template does not create itself and a task
   that another client cancelled are reopened with one write and no delete. One
   that another client cancelled and left a `COMPLETED` on is open without it.

**What stays**

5. N stays as it is, and the answer is still 200 with T open, when it was: edited
   through the API, postponed, edited by another client, completed, skipped, or
   moved to another list with an unchanged ETag. The same for an edit the copy
   has not seen, which the server refuses.
6. N stays after a restart, for which a new `KeptETags` and a new local copy of
   the same store stand. It stays when the answer to its create was lost and the
   skip was repeated, and when the template is gone.
7. N goes when only calcify changed it: an Update of another chore's completion,
   and a template edit that reaches open instances.
8. N goes when the cancel of a first skip failed and the repeated skip, by the
   same calcify, found N there.
9. T was completed and un-completed before, and a follow-up F of that completion
   was kept because it was edited, or its delete still waits. Skipping and
   unskipping T deletes N and leaves F.

**Refusals**

10. 404 for an unknown list and an unknown task. 412 for a stale ETag, also on an
    open task. 409 for an open and for a completed task, and so for a second
    unskip with T's new ETag. 422 without `If-Match`. 401 without a session. 502
    when the store fails the reopening. In each, T and N are unchanged and no
    delete is sent.
11. The reopening that another client beat is 412, and N stays.
12. The delete of N fails with a `StoreError`: 200, T is open, N stays, and one
    warning names it by UID and holds none of its text. N deleted elsewhere
    before the copy knows is 200 with no warning.

**At the same time**

13. An Update by the reactor holds N's list when the delete is asked for. Once it
    is let go, N is deleted at its new ETag. When another client's edit is what
    got in between, N stays and the delete is not sent again and again.
14. A skip of T sent while an unskip waits for the answer to its delete, with N
    in T's list and in another one, is seen waiting for the lock (2.5). Once the
    delete is let go both are 200. T is cancelled and there is one open next
    instance, with N's UID. The skip's `next` is that one.
15. An unskip sent while the skip waits for the answer to its cancel, with the
    ETag from before, is seen waiting for the lock too. Once the cancel is let go
    it is 412, and N stays.
16. Skip, unskip, skip and unskip again, on the in-memory store and on the CalDAV
    test server: after each skip one open next instance with the same UID, and
    after each unskip none. The second unskip deletes too.

**The whole app**

17. In `tests/test_chores.py`, against the CalDAV test server, with a poll
    interval of 60 seconds: an instance is skipped through the API, its template,
    which lets edits reach open instances, is renamed, and N has the new title on
    the server. Unskip then removes N from the server and leaves T with
    `STATUS:NEEDS-ACTION`. This shows that the API and the reactor share the kept
    ETags.
18. The `xfail` marker of `test_task_states` is removed, and the test passes on
    Radicale and on Stalwart. Its steps do not change, and no other marker does.
19. The README's Status paragraph says that a skip can be taken back, which
    removes the next instance unless somebody changed it or calcify was restarted
    since.

**Skipping once more, and two skips**

20. `test_two_skips_at_once_make_one_next_instance` keeps its two cases and is
    rewritten for the lock: the second skip is seen waiting for it (2.5) while
    the create of the first is held. Then the answers are 200 and 409, there is
    one next instance, and the store was asked for one create, one update and no
    delete. The other existing skip tests pass with no change except for what S3
    and S4 changed.
21. T was skipped, N was then completed, and T was unskipped, so N stayed. A
    second skip of T is 200, cancels T and makes nothing, and its `next` is N,
    completed, as the store holds it. An open follow-up N2 of N is not touched.
    The same when N was cancelled by another client. With no other open instance
    this is the accepted limit in section 4: the template has none left, and
    `POST /templates/{id}/instances` then makes one.

No test in this epic sleeps or relies on how long something takes. The tests
hold and release the store's answers.

## 4. Choices made here

- **A new reason goes before another client's comment.** Replacing that comment
  would lose their data [tenet 2], and putting the reason after it would show
  theirs as the reason.
- **Unblocking removes the comment that shows as the reason,** also if another
  client wrote it and the task was blocked without one. The phase plan says that
  leaving blocked always removes the reason (1.4), and nothing records who wrote
  it.
- **A `null` reason is accepted on a task that is not blocked.** The contract
  refuses "a reason", and `null` is none. A client can then send both fields
  whenever it unblocks.
- **S4 is its own story.** It moves the rule that decides what calcify may
  delete. A reviewer should judge that with no new route in the way.
- **The API deletes N, not the reactor.** The reactor could do it on seeing a
  cancelled task reopened, but then a reopening in another client would delete
  too, and design 6.4 gives unskip to calcify's client only.
- **Accepted limit: the delete is not tried again after a `StoreError`.** The
  reactor has a queue for that and the API has none. N is then left open beside
  T, and a member can delete it. Keeping one too many is the safe side [6.7]. It
  takes an outage that starts between two writes of one call.
- **Accepted limit: a reopening whose answer is lost** is 502 and leaves N. The
  next sync shows T open, and a second unskip is then 409.
- **Accepted limit: skipping T again can stop the chore if N is already
  finished.** It takes all of these: T is skipped, N is completed, skipped or
  cancelled, T is unskipped, the instance after N is deleted or there was none,
  and T is skipped again. The skip then finds N, makes nothing and cancels T. The
  chore has no open instance, though 6.4 says that a skip creates the next one.
  - What people see: the answer's `next` is a finished task, and the chore shows
    as not running with its Start button [6.7]. Nothing is lost.
  - Why it stays: the same state is left by a skip whose cancel failed, after
    which somebody completed N. There the contract asks for the instance that is
    there (phase plan, 1.3), and the reactor makes the one after it, perhaps a
    moment later. Nothing stored tells the two apart. Making another instance
    would give that chore two chains, or restart one that somebody stopped by
    deleting or cancelling its last instance.

## 5. Handed on

- **E5.4** adds one-time instances. Skipping one makes nothing, so `next` is
  `null`, and unskip then has nothing to delete without a change here. It also
  works out the assignee of N from the newest instance. An unskip deletes N, so
  the turn goes back by itself.
- **E5.6** replaces the template edit that criterion S5.17 uses with one that
  says `change_open_instances`, and changes that test.

## 6. Refute findings and how each was handled

| Finding | Handled |
| --- | --- |
| S5: skipping a task again after an unskip can silently stop the chore | Recorded as an accepted limit in section 4, with its consequence and why a skip can't tell this from a repeated one. 2.5 says what a second skip does, and S5 criterion 21 fixes it in a test. S3 criterion 3 and the `completed` case of `test_a_skip_repeated_after_a_stop_between_its_writes_finishes` stay as they are |
| S5: the shared lock makes an existing skip test time out, and the plan does not say so | Fixed. 2.5 says that the test is rewritten and the outdated comment goes, and that the lock is not narrowed. It also says how tests see a call wait, through a lock passed in `Context.skipping`. Criterion 20 covers the test, and 14 and 15 use the same lock |
| S1: the codec rule leaves out a state change that keeps the old reason | Fixed in 2.1: the check runs when the state or the reason changes. S1 criterion 13 names the case, for no state and for in progress |
