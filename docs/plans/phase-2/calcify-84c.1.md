# E2.1 Write path: epic plan

Epic: `calcify-84c.1` (lane Storage). Date: 2026-12-29. Revised after one
refute round; section 12 says how each finding was handled.

This epic makes calcify write. The store gains `create`, `update` and `delete`
(`WritableTaskStore`), and the local copy gains `create`, `change` and `delete`
(`TaskWriter`). It ends at `TaskWriter`: nothing is wired into `calcify.api`
(phase plan, section 3). Numbers in brackets are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
and the [phase plan](README.md), and beside
[the harness decisions](../../decisions/phase-2/harness.md), which bind it.

**Where the stories start.** The plan is written against `origin/main` at
`a6c7fe8`, which has the contract story, both harness stories (H1, H2) and
E2.4. S1's branch is cut from `origin/main`, not from a local `main` that may
be behind it: the stories rely on H1 and H2 (the fake's `remove` and list
methods, `object_lines` and `objects_by_uid` in `tests/support/caldav_client`,
`tests/test_caldav_premises.py`). Whoever runs the stories fetches first, and
fast-forwards the main checkout if it is behind.

## 1. Stories

Six stories, stacked in this order.

| Key | Story | Track | Stacked on |
| --- | --- | --- | --- |
| S1 | Give the in-memory store the three write methods | full | `origin/main` |
| S2 | Remove `PERCENT-COMPLETE` when a write changes the status | full | S1 |
| S3 | Create and delete tasks in the CalDAV store | full | S2 |
| S4 | Update tasks in the CalDAV store | full | S3 |
| S5 | Create, change and delete through the local copy | full | S4 |
| S6 | Reapply calcify's own changes after a refusal | full | S5 |

Why no story is light:

- S1 is a test fake, but it fixes the ETag, `Conflict` and `NotFound` rules
  that every state test in S5 and S6, and every handler test in E2.2, takes as
  the store's behavior. A wrong rule there hides a bug in the real thing.
- S2 is a few lines, but it is the one place calcify removes a line it does
  not model, an agreed exception to "every other line is kept" [tenet 2].
- S3 to S6 are the write path itself.

Why the store is two stories: S3 carries the plumbing (object requests, the
hrefs the store must now remember, what a sync owes the caller after a write,
`NotFound` for a list it does not manage) with the two writes that need no
read first. S4 is the write that edits what another client stored, and is
where tenet 2 is won or lost. Each is a review of its own.

Why the local copy is two stories: S5 carries the per-list locks and the three
writes a person's request makes, each refused at most once. S6 is `change`
with `if_match=None`, the loop that syncs and reapplies. That loop is where
design 5.7 is won or lost, and it gets a review that does not share attention
with the locking. Between the two, `change` with `if_match=None` raises
`NotImplementedError`, as the contract story's stubs do. Nothing calls it
before E2.2, which starts after this epic.

**Files, by story.** Nothing outside this list is changed.

| Story | Files |
| --- | --- |
| S1 | `tests/support/task_store.py`, `tests/test_task_store.py` |
| S2 | `src/calcify/codec/writing.py`, `tests/codec/test_write.py` |
| S3 | `src/calcify/store/client.py`, `src/calcify/store/store.py`, new `tests/store/test_write.py` |
| S4 | `src/calcify/store/store.py`, `src/calcify/store/client.py` if needed, `tests/store/test_write.py` |
| S5 | `src/calcify/state/local_copy.py`, `tests/state/helpers.py`, new `tests/state/test_write.py`, new `tests/state/test_write_caldav.py` |
| S6 | `src/calcify/state/local_copy.py`, `tests/state/helpers.py`, `tests/state/test_write.py`, `tests/state/test_write_caldav.py` |

- `tests/support/task_store.py` and `tests/test_task_store.py` are the agreed
  exception to lane ownership (phase plan, section 3), and S1 is the only
  story that touches them.
- No story changes `calcify.model`, `calcify.api`, `calcify.app`,
  `calcify.sources`, `tests/store/conftest.py`, or any other file under
  `tests/support/`. If a story finds a helper missing there, for example a
  stand-in that can see a `PUT`, that is a finding for triage, not a quiet
  edit.
- `src/calcify/app.py` needs no change: S3 narrows what `open_store` yields to
  `CalDavStore` and S5 narrows the parameter of `load_state` to
  `WritableTaskStore`, and the call in `app.py` type-checks before and after.

## 2. What the breakdown lists, and where each part lives

| Breakdown line | Where it is done |
| --- | --- |
| Create, update and delete through the local copy [7.2] | S5, on the store writes of S3 and S4 |
| `If-None-Match: *` on create [5.6] | S3 |
| `If-Match` on change [5.7] | S3 (delete), S4 (update) |
| The copy updated as soon as the server accepts [7.2] | S5 |
| A stale ETag surfaces as a conflict | S3 and S4 raise `Conflict`. S5 passes it on after one sync of the list |
| Calcify's own retries re-read and reapply [5.7] | S6, `change` with `if_match=None` |
| A status change removes `PERCENT-COMPLETE` (phase plan 1.2) | S2 |
| The fake's write methods (phase plan, section 3) | S1 |

## 3. Interfaces

Exactly as the phase plan fixes them (1.2). Nothing is added to
`calcify.model`.

```python
class WritableTaskStore(TaskStore, Protocol):
    async def create(self, task: Task) -> Task: ...
    async def update(self, task: Task) -> Task: ...
    async def delete(self, task: Task) -> None: ...


class TaskWriter(Protocol):
    async def create(self, task: Task) -> Task: ...
    async def change(
        self, list_id: ListId, uid: TaskUid, change: Callable[[Task], Task], *, if_match: ETag | None
    ) -> Task: ...
    async def delete(self, list_id: ListId, uid: TaskUid, *, if_match: ETag) -> None: ...
```

Two signatures inside the lane change, both in a way that keeps every caller
working:

- `open_store(config, timezone, *, now=...)` is annotated to yield a
  `CalDavStore`, the concrete class, from S3 on, and stays that way. A
  `CalDavStore` is a `TaskStore` in S3 and a `WritableTaskStore` from S4, and
  S4 adds the static check that says so. `now` is a `Callable[[], datetime]`
  that defaults to the current time in UTC. The codec needs it for `DTSTAMP`
  and `LAST-MODIFIED`.
- `load_state(store: WritableTaskStore) -> State`, and `State` satisfies
  `TaskWriter` as well as `TaskFeed` (S5).

## 4. Choices this plan makes

The phase plan leaves these open. None changes the design or the phase plan.

1. **Where a new object is stored.** At
   `<list URL>/<hex SHA-256 of the UID's UTF-8 bytes>.ics`.
   - The name is a function of the UID, so a second create of the same UID
     hits the same URL and `If-None-Match: *` refuses it [5.6].
   - The name is 64 hex digits whatever the UID holds, so no UID makes a path
     a server refuses. A percent-encoded UID does not have that property:
     Radicale answers 403 to any request for a name with an encoded slash.
   - Calcify never finds an object by building this name: it always uses the
     href the server gave.
2. **A UID that another client stored under another name.** `create` raises
   `Conflict` and sends nothing when the store's own map already holds that
   UID in the list. When the map does not hold it yet, the server's refusal
   (the `no-uid-conflict` precondition, RFC 4791) is also `Conflict`. Both
   test servers refuse such a `PUT` with that precondition: Radicale with 409,
   Stalwart with 403.
3. **What the store holds about a list between a write and the next sync.**
   Phase 1's map goes from an href's key to a UID, as of the list's token.
   Three things are added. A write never issues a new sync token: the caller's
   token stays valid.
   - **Hrefs.** A key can't be turned back into an href, and a write needs the
     href exactly as the server wrote it. So the store keeps, for each UID it
     has returned, the href. This is the map that learns an object the store
     creates and forgets one it deletes (phase plan 1.2). `update` and
     `delete` look only here.
   - **The map as of the token is not touched by a write.** A sync still
     reports the difference between the list at the token and the list now,
     and to it a write through the store is like anyone's write. So after a
     `delete` of a task the token's map holds, the next sync reports the UID
     as removed, once, as it would for another client's delete.
   - **Created since the token.** The store remembers each object it created
     since the list's token and has not itself deleted. The next sync at that
     token treats these as part of what the caller knows: one that the sync
     report does not name is fetched with the objects the report does name,
     and one that is gone, or no longer reads as a task, is reported as
     removed. This is needed because a server may leave out of a sync report
     an object that was created and deleted since the token (RFC 6578), and
     Stalwart does. Without it, a task calcify creates and another client
     deletes before the next sync stays in the local copy for good.
   - An object created and deleted through the store since the token is
     forgotten in full, and the next sync reports nothing for it.
   - A `load`, or a sync that issues a new token, starts all of this afresh.
4. **An object the store has never returned.** `update` and `delete` of a task
   whose list and UID the store holds no href for raise `Conflict` and send
   nothing. To the store the object is gone. The local copy then syncs and
   finds out what is true.
5. **`update` reads before it writes.** It fetches the object, and if the ETag
   it gets is not `task.etag` it raises `Conflict` without a `PUT`. Otherwise
   it edits that text with `codec.update` and sends it with
   `If-Match: task.etag`, so a change between the read and the write is still
   refused by the server.
6. **What a write returns.** After the server accepts a `create` or `update`,
   the store reads the object back with the same multiget and decode that
   `load` and `sync` use, and returns that. A server may rewrite what it
   stores or leave the ETag off its answer, and this is what makes the
   returned task equal what the next sync reports. If the object can't be read
   back as a task, the write raises `StoreError`. The next sync shows what the
   server holds.
7. **Which answers are a conflict.** 412 on any write. 404 on a `GET`, `PUT`
   or `DELETE` of an object. On create, also a refusal that carries
   `no-uid-conflict`. Any other answer that is not a success is `StoreError`,
   as is no answer. Both test servers answer 412 to a `PUT` with `If-Match`
   on an object that is gone, and 404 to a `DELETE` of one.
8. **The store always sends.** `update` does not skip a write that changes
   nothing. Skipping is the local copy's job (phase plan 1.2).
9. **One lock per list.** A write takes its list's lock. A sync takes each
   list's lock for as long as it syncs that list, and reads what it holds for
   the list only after it has the lock. So a write to one list does not wait
   for the sync of another. E2.5 keeps the locks in step with the lists.
10. **A sync after a refusal that itself fails.** With `if_match` given, the
    refusal still raises `Conflict`, and the failed sync is logged. The write
    was refused, and that is the answer (S5). With `if_match=None` there is
    nothing to reapply to, so the `StoreError` propagates (S6).
11. **The third refusal.** With `if_match=None`, the list is synced after
    every refusal, the third included, so the stream is current when
    `Conflict` is raised (S6).
12. **`create` and a conflict.** `State.create` passes the store's `Conflict`
    on and does not sync. The reactor's derived UIDs make this the harmless
    "already created" case [5.6], and the next poll brings the object in.
13. **What the callable may return.** The task for the same list and UID. A
    result with another `list_id` or `uid` raises `ValueError` and nothing is
    sent. The result's ETag is ignored: the write is sent with the held
    task's.
14. **`PERCENT-COMPLETE`.** The line is removed when the task's status differs
    from the status the object reads as. A write that only rewrites the
    `STATUS` line beside an unchanged status, such as one that adds a
    completion time, keeps it.

## 5. S1: Give the in-memory store the three write methods

`InMemoryTaskStore` satisfies `WritableTaskStore`. `put` and `remove` stay as
they are: they act as another client.

**Rules.**

- Each of the three raises `StoreError` while the store is unreachable, before
  anything else.
- Each raises `NotFound` for a list the fake does not have. `load` and `sync`
  keep raising `StoreError` for it.
- `create` ignores `task.etag`. It raises `Conflict` if the list holds that
  UID. Otherwise it stores the task and returns it with a new ETag.
- `update` raises `Conflict` if the list does not hold the UID, or holds it at
  another ETag. Otherwise it stores the task and returns it with a new ETag.
- `delete` raises `Conflict` under the same two conditions. Otherwise the task
  is gone.
- ETags come from the same counter as `put`'s, so no two are ever equal.
- A refused write changes nothing.
- The fake does not judge values: it never raises `UnwritableTask`.
- `sync` follows choice 3, so that the fake and the CalDAV store tell the
  local copy the same thing:
  - A write issues no token, and a sync with a token from before the write
    gives a `DeltaSync` that reports the write like any other change.
  - A task that `create` stored since the token was issued, and that is gone
    at the sync (another client's `remove`), is in `removed`.
  - A task that `create` stored and `delete` removed since the token is not
    reported at all.

**Acceptance criteria.** Each is a test in `tests/test_task_store.py`.

1. A static check: `InMemoryTaskStore` is assignable to `WritableTaskStore`
   (a typed assignment in the test module, which basedpyright checks).
2. `create` returns the task with an ETag that differs from the one given,
   and `load` then gives exactly the returned task.
3. `create` with a UID the list holds raises `Conflict`, and `load` gives what
   it gave before.
4. `create` gives the same result whatever `task.etag` holds.
5. `update` with the held ETag returns the task with a new ETag, and `load`
   gives the returned task.
6. `update` with a stale ETag raises `Conflict`, and the stored task is
   unchanged. The same for a UID the list does not hold.
7. `delete` with the held ETag removes the task. With a stale ETag, or for a
   task another client already removed, it raises `Conflict`.
8. Each of the three raises `NotFound` for an unknown list, and for a list
   removed with `remove_list`. `load` on the same list raises `StoreError`.
9. Each of the three raises `StoreError` while unreachable, also for an
   unknown list.
10. After `create` or `update`, a `sync` with a token from before is a
    `DeltaSync` that reports the task, equal to the one the write returned.
    After `delete` of a task the list held when the token was issued, it is a
    `DeltaSync` with the UID in `removed`, and the sync after that one reports
    nothing.
11. `create`, then `remove` as another client, then a `sync` with a token from
    before the `create`: the UID is in `removed` and not in `upserted`. The
    sync after that one reports nothing.
12. `create`, then `delete` with the returned task, then a `sync` with a token
    from before: nothing is upserted and nothing is removed.
13. An ETag from `create` or `update` never equals one from `put`.

**Checks.** The scoped checks and end gates. The Stalwart gate does not apply.

## 6. S2: Remove `PERCENT-COMPLETE` when a write changes the status

In `codec.update` only. `codec.create` writes no such line and is unchanged.

**Rules.**

- When the task's status differs from the status the object reads as, the
  written text has no `PERCENT-COMPLETE` line in the VTODO.
- In every other case the line is kept exactly as it was.
- Nothing else about the text changes because of this rule.

**Acceptance criteria.** Each is a test in `tests/codec/test_write.py`.

1. Reopening an object that has `STATUS:COMPLETED`, `COMPLETED` and
   `PERCENT-COMPLETE:100` gives text with no `PERCENT-COMPLETE` line, with
   `STATUS:NEEDS-ACTION`, and with no `COMPLETED` line.
2. Completing an object that has `PERCENT-COMPLETE:50` gives text with no
   `PERCENT-COMPLETE` line.
3. The same for an object with `STATUS:IN-PROCESS` and `PERCENT-COMPLETE:50`
   that is completed, and for an open object that is cancelled.
4. A new summary on an object with `PERCENT-COMPLETE:50` keeps the line, byte
   for byte. So does a new summary on a completed object with
   `PERCENT-COMPLETE:100`.
5. Saving a task as read keeps the line (no change at all, as today).
6. A status change on an object with no `PERCENT-COMPLETE` line gives the same
   text as before this story.
7. A `PERCENT-COMPLETE` line inside a `VALARM`, or in a second component of
   the object, is not removed.
8. In criteria 1 to 3, every line other than `STATUS`, `COMPLETED`,
   `PERCENT-COMPLETE`, `DTSTAMP` and `LAST-MODIFIED` is as it was.

**Checks.** The scoped checks and end gates, and the Stalwart gate, as the
change is under `src/calcify/codec/`.

## 7. S3: Create and delete tasks in the CalDAV store

`CalDavStore` gains `create` and `delete`, the request functions they need in
`store/client.py`, the clock, and what choice 3 says it holds about a list.

**Rules.**

- Phase plan 1.2, "The store", for `create` and `delete`, with choices 1 to 4,
  6 and 7 above.
- A write to a list the store does not manage raises `NotFound`. The store
  looks the lists up again once before it says so, as reads do. No object
  request is sent.
- `create`: the codec builds the text first, so `UnwritableTask` is raised
  before any request.
- The requests go through `store/client.py`, like every other request. A
  failure names only the path, never the configured URL.
- Choice 3 in full, in this story: the hrefs, the sync after a `delete`, and
  the objects created since the token. The sync that checks a created object
  the report left out uses the multiget it already sends, and sends none when
  there is nothing to fetch.
- **How the tests get the store.** `open_store`'s return annotation becomes
  `AsyncGenerator[CalDavStore]` in this story. The tests open the store with
  `open_store`, as `tests/store/test_sync.py` does, and hold it as a
  `CalDavStore` imported from `calcify.store.store`, so `store.create` and
  `store.delete` type-check under strict basedpyright with no cast, no
  `isinstance` and no `# pyright: ignore`. `tests/store/test_sync.py` and
  `tests/store/conftest.py` are not changed.

**Acceptance criteria.** Each is a test in `tests/store/test_write.py`, on the
real CalDAV test server through the `caldav_server` fixture, with the `client`
fixture as the other client. They pass on Radicale and on Stalwart. "Read
directly" means with the helpers in `tests/support/caldav_client`.

Create:

1. `create` of a task with every modeled field set returns a task equal to
   the one given, but for the ETag. Read directly, the list holds one object
   with that UID (`objects_by_uid`), and its ETag (`etag`) is the returned
   one.
2. After `create`, a `sync` with the token from the `load` before it reports
   the task, equal to the one `create` returned. A `load` gives it too.
3. A second `create` with the same UID raises `Conflict`. Read directly, the
   object has the ETag it had.
4. `create` with a UID that another client stored under another file name
   raises `Conflict`, both when the store has loaded the list since and when
   it has not. The list still holds one object with that UID.
5. `create` gives the same result whatever `task.etag` holds.
6. A UID with a space, a slash and a non-ASCII letter can be created, synced
   and deleted. Read directly, the last segment of the object's URL is 64 hex
   digits and `.ics`.
7. `create` of a task the codec refuses raises `UnwritableTask`, and the list
   holds no new object.
8. `create`, and `delete`, on an excluded list raise `NotFound`, and so do
   both on a calendar that holds only events and on a list that does not
   exist. Read directly, the excluded calendar holds what it held.

Delete:

9. `delete` of a task as loaded removes the object: `objects_by_uid` no longer
   has it. The next `sync` with the token from that `load` is a `DeltaSync`
   with the UID in `removed`, and the sync after that one reports nothing.
10. `delete` of a task another client has changed since raises `Conflict`,
    and the object is still there with the other client's ETag.
11. `delete` of a task another client has already deleted raises `Conflict`.
12. `delete` of a task the store never returned raises `Conflict`. So does a
    second `delete` of a task the store has deleted.
13. A task created through the store can be deleted with the returned task,
    with no `load` or `sync` between. The next `sync` with the token from
    before the `create` is a `DeltaSync` that upserts nothing and removes
    nothing.

What the store holds between a write and the next sync (choice 3):

14. After `create` and after `delete`, a `sync` with the token from before
    returns a `DeltaSync`, not a `FullSync`: a write issues no token.
15. `create` through the store, then the other client deletes the object
    directly (`delete_object`), then a `sync` with the token from before the
    `create`: a `DeltaSync` with the UID in `removed` and not in `upserted`.
    The sync after that one reports nothing.
16. `create` through the store, the other client deletes the object directly,
    then `delete` with the task `create` returned raises `Conflict`. The
    `sync` after it, with the token from before the `create`, has the UID in
    `removed`.
17. `create` through the store, then the other client changes the object
    directly, then a `sync` with the token from before: the task is upserted
    once, with the other client's summary and ETag, and is not removed.

Failures:

18. With the server unreachable, `create` and `delete` raise `StoreError`, and
    the message does not contain the account's password.

**Checks.** The scoped checks, the end gates and the Stalwart gate.

## 8. S4: Update tasks in the CalDAV store

`CalDavStore` gains `update` and so satisfies `WritableTaskStore`.

**Rules.**

- Phase plan 1.2, "The store", for `update`, with choices 3 to 8 above.
- The text that is edited is the text the server holds, fetched for this
  write. The store keeps no object text between calls.
- `UnwritableTask` from the codec is raised before the `PUT`. A fetched
  object that the codec can't read is `StoreError`.
- `open_store`'s annotation stays `CalDavStore`. This story adds only the
  static check of criterion 1, and its tests hold the store as S3's do.

**Acceptance criteria.** Tests in `tests/store/test_write.py`, on the real
server, passing on Radicale and on Stalwart.

1. A static check: what `open_store` yields is assignable to
   `WritableTaskStore` (a typed assignment in the test module).
2. An object another client stored with `X-APPLE-SORT-ORDER`, `LOCATION` and
   a `VALARM` calcify can't read is loaded, given a new summary and updated.
   Read directly (`object_lines`), it has the new summary, and every line
   other than `SUMMARY`, `DTSTAMP` and `LAST-MODIFIED` is as the server gave
   it before the write.
3. `update` returns the task with the new summary and an ETag that is the one
   read directly, and differs from the one before.
4. After `update`, a `sync` with the token from before reports the task,
   equal to the one `update` returned.
5. Each modeled field can be set, changed and cleared through `update`, and
   the returned task has the value. One parametrized test over the fields.
6. `update` with the ETag from before another client's write raises
   `Conflict`. Read directly, the object is the other client's, with its
   ETag.
7. `update` of a task another client deleted raises `Conflict`, and the list
   does not get the object back.
8. `update` of a task the store never returned raises `Conflict`.
9. Completing a task whose object another client stored with
   `PERCENT-COMPLETE:50` stores an object with `STATUS:COMPLETED`, a
   `COMPLETED` line and no `PERCENT-COMPLETE`, read directly.
10. The case the exception exists for, on its own seeded object: another
    client stores an object with `STATUS:COMPLETED`, a `COMPLETED` line and
    `PERCENT-COMPLETE:100`. The store loads it, and `update` reopens it. Read
    directly, the object has `STATUS:NEEDS-ACTION` and neither a `COMPLETED`
    nor a `PERCENT-COMPLETE` line. The seeded object is read directly before
    the update too, and has the `PERCENT-COMPLETE` line then, so the test
    fails if a server drops the line by itself.
11. `update` on an excluded list raises `NotFound`, and the object there has
    the ETag it had.
12. `update` with a value the codec refuses raises `UnwritableTask`, and the
    object has the ETag it had.
13. Two updates in a row work, the second with the task the first returned.
14. A task created through the store can be updated with the returned task,
    with no `load` or `sync` between.
15. `create` through the store, the other client deletes the object directly,
    then `update` with the task `create` returned raises `Conflict`. The
    `sync` after it, with the token from before the `create`, has the UID in
    `removed`, and the list does not get the object back.
16. With the server unreachable, `update` raises `StoreError`.

**Checks.** The scoped checks, the end gates and the Stalwart gate.

## 9. S5: Create, change and delete through the local copy

`State` gains `create`, `change` and `delete`. `load_state` takes a
`WritableTaskStore`. `change` with `if_match=None` raises
`NotImplementedError` until S6.

**Rules.**

- Phase plan 1.2, "The local copy", but for the `if_match=None` rule, with
  choices 9, 10, 12 and 13 above.
- The order of checks in `change` and `delete` is the phase plan's: held, then
  the ETag, then the callable or the open check. The checks run under the
  list's lock, on the copy as it is then.
- An accepted write replaces the held task (or adds or drops it) and publishes
  the one change in the same step, with no `await` between, as `_replace`
  does for a sync. The held list keeps its sync token.
- A sync of one list after a refusal runs inside the write's hold of that
  list's lock, and publishes what it finds like any sync.
- `change` does not judge status. A callable that refuses a finished task
  raises `WrongStatus` itself (E2.2). `delete` does check: the held task must
  be open.
- The single lock around `State.sync` is replaced by the per-list locks of
  choice 9. A call to `sync` made while another runs still waits for each
  list, then syncs it.

**Acceptance criteria.** Tests in `tests/state/test_write.py`, against the
fake from S1. Where a test must see what the store was asked, or make it
refuse or fail, it uses a subclass in `tests/state/helpers.py`.

Create:

1. A static check: `State` is assignable to `TaskWriter` and to `TaskFeed`.
2. `create` returns the store's task with its ETag. A subscriber gets one
   `TaskAdded` with that task, and it is there before `create` returns. A new
   subscription has it in `open_tasks`.
3. `create` in a list the copy does not hold raises `NotFound`, and the store
   is not called.
4. `create` when the store raises `Conflict` raises `Conflict`. Nothing is
   published and no sync is asked of the store.
5. A `sync` after `create` publishes nothing.
6. `create`, then another client removes the task (`remove`), then `sync`:
   the subscriber gets one `TaskDeleted`, and a new subscription does not
   have the task.

Change with `if_match`:

7. `change` returns the stored task with a new ETag. A subscriber gets one
   `TaskUpdated(before, after)`. A `sync` after it publishes nothing.
8. Unknown list, and unknown UID: `NotFound`. The callable is not called and
   the store is not called.
9. A stale `if_match`: `Conflict`. The callable is not called and the store
   is not called. The ETag is compared as an exact string: the held ETag
   without its quotes, or with a `W/` prefix, is stale.
10. Order: an unknown task with any `if_match` is `NotFound`. A stale
    `if_match` with a callable that would raise is `Conflict`.
11. The callable's exception propagates, as itself, and the store is not
    called. Tested with `WrongStatus` and with `UnknownMember`.
12. A callable that returns the held task unchanged: the held task is
    returned, the store is not called and nothing is published.
13. A callable whose result has another `uid`, or another `list_id`, raises
    `ValueError`, and the store is not called.
14. The server refuses (another client changed the task, and the copy has not
    synced): `Conflict` is raised, the store's `update` was called once, and
    the subscriber got a `TaskUpdated` to the other client's task before the
    exception. The callable was called once.
15. As 14, but the other client deleted the task: the subscriber gets
    `TaskDeleted`, and `Conflict` is raised.
16. As 15, for a task that was created through `create` and never synced: the
    subscriber gets `TaskDeleted`, `Conflict` is raised, and the same `change`
    again raises `NotFound`.
17. As 14, but the sync fails with `StoreError`: `Conflict` is still raised,
    the copy holds what it held, and a warning is logged.
18. A finished task can be changed: a callable that reopens a completed task
    is written, and the subscriber gets `TaskUpdated` from completed to open.
19. `change` with `if_match=None` raises `NotImplementedError`, and neither
    the callable nor the store is called. S6 removes this test.

Delete:

20. `delete` of an open task: a subscriber gets one `TaskDeleted`, the task is
    not in a new subscription, and a `sync` after it publishes nothing.
21. Unknown list, and unknown UID: `NotFound`. A stale `if_match`: `Conflict`.
    A completed task, and a cancelled one, with the right ETag: `WrongStatus`.
    The store is not called in any of them.
22. Order: a completed task with a stale `if_match` is `Conflict`.
23. The server refuses because another client changed the task: `Conflict`,
    after a `TaskUpdated` to the other client's task. Not reapplied: the
    store's `delete` was called once.
24. The server refuses because another client already deleted the task:
    `Conflict`, after a `TaskDeleted`. The same for a task that was created
    through `create` and never synced.

Failures and locking:

25. `StoreError` from the store's `create`, `update` or `delete` propagates.
    Nothing is published, and the copy holds what it held.
26. `UnwritableTask` from the store's `create` or `update` propagates in the
    same way.
27. A write to a list whose sync is held back does not reach the store until
    the sync is released, and then succeeds against the synced copy.
28. A sync that starts while a write to a list is held back does not ask the
    store about that list until the write has finished, and then publishes
    nothing for the written task.
29. A write to one list finishes while the sync of another list is held back.
30. Two writes to one task with the same `if_match`, started together: one
    returns, the other raises `Conflict`, and the store's `update` was called
    once.
31. The existing tests in `tests/state/` pass unchanged, but for imports.

Against the real server, in `tests/state/test_write_caldav.py`, with
`open_store` under `load_state`. These pass on Radicale and on Stalwart:

32. `create`, `change` and `delete` through `State` each leave the server
    holding what the subscriber was told, read directly, with the ETag the
    call returned.
33. The order of checks: a `change` with a stale `if_match` and a callable
    that raises gives `Conflict`, and a `delete` of a completed task gives
    `WrongStatus`. In both, read directly, the object has the ETag it had.
34. Another client writes directly, then `change` with the ETag the copy
    holds: `Conflict`, and the subscriber has a `TaskUpdated` whose task has
    the other client's summary and ETag. Read directly, the object is the
    other client's.
35. A `create` in an excluded list raises `NotFound`, and the excluded
    calendar holds no object.
36. `create` through `State`, then the other client deletes the object
    directly, then `State.sync`: the subscriber gets one `TaskDeleted`, and a
    new subscription does not have the task.
37. `create` through `State`, then the other client deletes the object
    directly, then `change` with the ETag `create` returned: `Conflict`, and
    the subscriber got a `TaskDeleted` before it. The same `change` again
    raises `NotFound`. The same pair of outcomes for `delete`.

**Checks.** The scoped checks, the end gates and the Stalwart gate, as
`tests/state/test_write_caldav.py` uses the `caldav_server` fixture.

## 10. S6: Reapply calcify's own changes after a refusal

`State.change` with `if_match=None`: calcify's own changes, which are
completing in E2.2 and the reactor in phase 3 [5.7].

**Rules.**

- Phase plan 1.2, "With `if_match=None`", with choices 10, 11 and 13 above.
- An attempt is: the checks of the phase plan's order, without the ETag check,
  on the task the copy holds then; then one `update`. There are at most three
  attempts.
- After each refusal the list is synced once, the third refusal included.
  Then, if the task is no longer held, `NotFound`. After the third,
  `Conflict`.
- The callable is called again for each attempt, with the task as the sync
  left it. Its exception ends the loop and propagates. A result equal to the
  held task ends the loop and returns the held task.
- The whole loop runs inside one hold of the list's lock, so no other write
  to the list and no other sync of it comes between an attempt and the next.
- Everything S5 fixed for `if_match` given stays as it is.

**Acceptance criteria.** Tests in `tests/state/test_write.py`, against the
fake, with the subclass in `tests/state/helpers.py` where a test must make the
store refuse. S5's criterion 19 and its test are removed.

1. No refusal: as S5's criterion 7, with one call to the store's `update`,
   whatever ETag the held task has.
2. Unknown list, and unknown UID: `NotFound`, and neither the callable nor
   the store is called. The callable's exception on the first attempt
   propagates and the store is not called. A callable that returns the held
   task unchanged: the held task is returned and the store is not called.
3. One refusal, then accepted: the callable is called twice, the second time
   with the other client's task. The stored task has the other client's
   change and calcify's. The subscriber gets the other client's change, then
   calcify's.
4. Two refusals, then accepted: three calls to the store's `update`, and the
   stored task has both of the other client's changes and calcify's.
5. Three refusals: `Conflict` after exactly three calls to the store's
   `update`, and three syncs of that list and of no other list. The
   subscriber has the other client's third change before the exception.
6. Refused, and after the sync the task is gone: `NotFound`, after a
   `TaskDeleted`. The store's `update` was called once.
7. As 6, for a task that was created through `create` and never synced, and
   that another client removed.
8. Refused, and on the second attempt the callable raises `WrongStatus`: it
   propagates, and the store's `update` was called once.
9. Refused, and on the second attempt the callable returns the task
   unchanged: the held task is returned and the store's `update` was called
   once.
10. Refused, and the sync fails with `StoreError`: `StoreError` propagates,
    and the store's `update` was called once.
11. `UnwritableTask` from the store's `update` propagates after one call, and
    no sync is asked of the store.
12. A callable whose result has another `uid` or `list_id` on the second
    attempt raises `ValueError`, and the store's `update` was called once.
13. While a `change` with `if_match=None` is held back between its first
    refusal and its second attempt, a second write to that list does not
    reach the store, and a write to another list finishes.

Against the real server, in `tests/state/test_write_caldav.py`. These pass on
Radicale and on Stalwart:

14. Another client writes directly, then `change` with `if_match=None` that
    completes the task: it returns a completed task, and read directly the
    object is completed and has the other client's summary.
15. `create` through `State`, then the other client deletes the object
    directly, then `change` with `if_match=None`: `NotFound`, and the
    subscriber got one `TaskDeleted` before it. Read directly, the list does
    not hold the object.
16. A task loaded at start that the other client deletes directly, then
    `change` with `if_match=None`: `NotFound`, after one `TaskDeleted`.

**Checks.** The scoped checks, the end gates and the Stalwart gate.

## 11. Not in this epic

- Routes, status codes, the `Context` and `calcify.app`. E2.2 gives the api
  its `TaskWriter` and maps `Conflict`, `NotFound`, `WrongStatus`,
  `UnwritableTask` and `StoreError` to answers.
- The callables: patching fields, completing, reopening, and `assign`. E2.2.
- Random UIDs for new tasks. E2.2 makes them; the store takes the UID given.
- List changes, and keeping the per-list locks in step with lists that come
  and go. E2.5, next in this lane.
- The reactor, which is the first user of `change` with `if_match=None`
  beyond `/complete`. Phase 3.
- Any change to `tests/support/` beyond the fake in S1.

## 12. Refute findings, and how each was handled

One refute round. No finding changes the design or the phase plan.

1. **A percent-encoded UID as the file name can't pass S3's criterion 6 on
   Radicale.** Accepted. Choice 1 now names the object by the hex SHA-256 of
   the UID. Criterion 6 keeps the space, the slash and the non-ASCII letter,
   and also checks the shape of the name. Choices 2 and 7 now record what the
   refuter's probe confirmed on both servers, and choice 2 no longer treats
   Stalwart's answer as an open premise.
2. **A task calcify creates and another client deletes before the next sync
   stays in the local copy for good.** Accepted, with the full fix and not
   the partial one. Choice 3 now says what the store holds between a write
   and the next sync: the objects created since the token are checked by the
   next sync and reported as removed when gone. The fake follows the same
   rule (S1, rules and criteria 11 and 12). Real-server criteria were added:
   S3 15 to 17, S4 15, S5 36 and 37, and S6 15 for `change` with
   `if_match=None` ending in `NotFound`. Fake criteria were added for the
   local copy: S5 6, 16 and 24, and S6 7.
3. **"The map forgets a deleted object" contradicted "the next sync reports
   the UID as removed, once".** Accepted. Choice 3 states one behavior: the
   href map that writes use forgets a deleted object, and the map as of the
   token is not touched by a write, so the next sync reports the delete once,
   like another client's. An object created and deleted through the store
   since the token is reported not at all. S3's criteria 9, 12 and 13 and
   S1's criteria 10 and 12 say the same for the store and for the fake.
4. **S3's tests could not reach `create` and `delete` through `open_store`
   under strict type checking.** Accepted. `open_store` is annotated to yield
   `CalDavStore` from S3 on (sections 3 and 7), the tests hold the store as
   that class, and S4 adds only the static check against `WritableTaskStore`.
   No cast is written in S3 for S4 to remove.
5. **S4's criterion 9 did not test the case the `PERCENT-COMPLETE` exception
   exists for.** Accepted. The reopen half is now criterion 10, on its own
   object that another client seeded as completed at 100 percent.
6. **S5 was large for one review.** Accepted, with the cut the finding
   proposed. S5 is the locks, `create`, `change` with `if_match` and
   `delete`. S6 is `change` with `if_match=None`. Section 1 says why, and
   what `if_match=None` does between the two.
7. **The plan is written against `origin/main`, and the main checkout was
   behind it.** Nothing in the plan's content changes. The header now says
   that S1 is cut from `origin/main` after a fetch, and that the main
   checkout is fast-forwarded first if it is behind. This plan was left
   uncommitted, as its task asked; committing it is the workflow's step.
