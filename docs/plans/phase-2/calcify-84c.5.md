# E2.5 List changes: epic plan

Epic: `calcify-84c.5` (lane Storage). Date: 2026-12-30. Revised after two
refute rounds; section 9 says what changed.

This epic makes calcify notice task lists that appear, are renamed or go away
while it runs. Each sync asks the store for its lists again, and the local
copy publishes `ListAdded`, `ListUpdated` and `ListRemoved` with the task
changes that go with them [3.2]. It ends at `Subscription.changes`: E2.3 has
already merged the mapping to `list.upserted` and `list.removed` (phase plan
1.3). Numbers in brackets are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
and the [phase plan](README.md), and beside the decisions in
[`docs/decisions/phase-2/`](../../decisions/phase-2/), which bind it.

**Where the stories start.** The plan is written against `origin/main` at
`fbfbef0`, which has the contract, the harness (H1, H2), the phase test, E2.1,
E2.3 and E2.4. S1's branch is cut from `origin/main`. The main checkout was
behind it when this was written, so whoever runs the stories fetches first.

## 1. Stories

Three stories, stacked in this order.

| Key | Story | Track | Stacked on |
| --- | --- | --- | --- |
| S1 | Warn about an unknown excluded list once, and pin what the store does when lists change | full | `origin/main` |
| S2 | Publish new and renamed lists at each sync | full | S1 |
| S3 | Publish removed lists, and refuse writes to them | full | S2 |

Why no story is light:

- S1 changes little code: when the store warns about a name in
  `exclude_lists`. But the rule for warning again is a judgment a reviewer may
  argue with, and from S2 on it runs at every poll. Its other tests pin what
  the store does on two real servers when a list is renamed, deleted or made
  again. S3 rests on those pins in place of a store change (choice 14), so
  they deserve a full review.
- S2 makes the set of lists in the local copy change while subscribers and
  writers use it. What is published, in what order, and what a failed lookup
  or a failed load leaves behind are all worth an argument.
- S3 takes a list away while a write to it may be waiting for its lock.

Why the local copy is two stories: adding and renaming never take anything
from a writer. Removing does, and its review should not share attention with
the lookup itself. Between the two, a removed list behaves as it does today:
its sync fails at each poll, is logged, and its tasks stay.

**Files, by story.** Nothing outside this list is changed.

| Story | Files |
| --- | --- |
| S1 | `src/calcify/store/store.py`, `tests/store/test_lists.py`, new `tests/store/test_list_changes.py` |
| S2 | `src/calcify/state/local_copy.py`, `src/calcify/state/subscriber.py`, `tests/state/helpers.py`, `tests/state/test_sync.py`, new `tests/state/test_lists.py`, new `tests/state/test_lists_caldav.py` |
| S3 | `src/calcify/state/local_copy.py`, `tests/state/helpers.py`, `tests/state/test_lists.py`, `tests/state/test_lists_caldav.py` |

- No story changes `calcify.model`, `calcify.api`, `calcify.app`,
  `calcify.sources`, `calcify.codec`, `tests/store/conftest.py` or anything
  under `tests/support/` (phase plan, section 3). The fake's `add_list`,
  `rename_list` and `remove_list` (H1) and `make_calendar`, `rename_calendar`
  and `delete_calendar` in `tests/support/caldav_client` (H2) are there. If a
  story finds a helper missing, that is a finding for triage, not a quiet
  edit.
- `tests/state/helpers.py` is this lane's own file. S2 lists what
  `WatchedStore` gains there.
- `src/calcify/app.py` needs no change: polling already calls `State.sync`.
- The phase test is not touched. Its step 10 is this epic's behavior over
  HTTP, and E2.2 makes it pass.

## 2. What the breakdown lists, and where each part lives

| Breakdown line | Where it is done |
| --- | --- |
| Rediscover lists on each sync [3.2] | S2 (the lookup, new and renamed lists), S3 (removed lists), on a store that S1 makes fit to be asked at every poll |
| Send `list.upserted` and `list.removed` | Already merged by E2.3 (`api/wire.change_event`). S2 and S3 publish the `ListChange` values it maps |

## 3. What was checked, and how

**Run on both test servers** while the first version of this plan was
written, with the store as it is on `origin/main`:

- A calendar made after the first `lists()` is in the next `lists()`.
- After a rename (`rename_calendar`), `lists()` gives the same id with the new
  name, and a `sync` with the token from before is a `DeltaSync` that reports
  nothing. A rename does not cost a reload.
- **Stalwart refuses to delete an account's default calendar** (403,
  `default-calendar-needed`). A test that deletes a calendar first makes
  another one that stays, and makes it first, as
  `tests/test_caldav_premises.py` does.
- After a delete, `lists()` leaves the list out, and `load` and `sync` of it
  raise `StoreError`.
- **A calendar deleted and made again at the same URL.** A `sync` with the
  token from before the delete gives a `FullSync` on Radicale, which refuses
  the token. On Stalwart it gives a `DeltaSync` that upserts the new
  calendar's task and removes nothing. Choice 2 says where the local copy can
  still meet this, and choice 14 why the store is not changed for it.
- The servers give the lists in different orders. No test asserts the order
  of `lists()`.

**Read from the code on `origin/main`, not run:**

- `CalDavStore.lists` logs `exclude_lists names %r, which is no list on the
  account` on every call, for each excluded name that is not a calendar. Today
  that is once, at startup. With a lookup at every poll it would be once every
  30 seconds for as long as calcify runs. S1 changes it.
- `CalDavStore.load` asks the server with an empty token and replaces
  everything the store holds about the list: its record and its hrefs. So a
  list that the local copy loads afresh is right whatever the store held
  before. S1's criterion 8 pins this on both servers.
- Only `Polling.run` calls `State.sync` (`src/calcify/app.py`), and it awaits
  each call, so two passes never overlap today. Phase 5 adds a push source
  beside the poll [3], and an existing test starts two syncs at once, so the
  plan keeps overlapping passes safe (choice 4).

If one of S1's pins fails on `origin/main`, that is a finding for triage. It
is not a reason to change more of `store.py` inside S1.

## 4. Choices this plan makes

The phase plan leaves these open. None changes the design or the phase plan.

1. **A list is its id.** The id is the last segment of the calendar's URL, as
   in phase 1. A list whose display name changes is the same list
   (`ListUpdated`). A calendar that moves to another URL is one list removed
   and one added.
2. **For Dan to see: a list deleted and made again at the same URL between
   two syncs.** Calcify sees one list both times, so it publishes no list
   change, or a `ListUpdated` if the name differs, and syncs with the token it
   has. On Radicale that reloads the list and all is right. On Stalwart, the
   server the design targets, the old tasks stay in the local copy until a
   restart (section 3). The plan leaves this as a known limit:
   - It needs the same URL segment within one poll interval, 30 seconds by
     default. Reminders and most clients name a new calendar with a fresh
     UUID.
   - A fix needs something that tells the two calendars apart, and neither
     test server is known to give one. Finding out is a story of its own.
   - When a lookup between the delete and the new calendar saw the list gone,
     everything is right on both servers: S3 removes the list, and the copy
     loads it afresh when it is back (choice 7).
   - **A bead tracks it**, so the limit is on record outside this file. It is
     filed when this epic's story beads are made. If it is still missing when
     S3 is handed off, S3's session close files it. Title: "A task list
     deleted and made again at the same URL between two syncs keeps its old
     tasks on Stalwart". Type bug, priority P3, label `lane:storage`, found
     from `calcify-84c.5`, not a child of the phase epic, so it does not hold
     the phase gate. Its text names section 3's finding, this choice, and the
     store's side of it in choice 14.
3. **A lookup that succeeds is believed.** If the server answers with no
   lists, every list is removed and every open task leaves the stream. The
   next lookup that names them brings them back with a full load. Only a
   `StoreError` keeps the lists (phase plan 1.2). The local copy is a cache,
   so nothing is lost on the server.
4. **One pass at a time.** `State.sync` runs under one lock of its own, held
   for the whole pass: the lookup, the list changes and the task syncs. A
   second pass started meanwhile waits, then runs in full. So only one pass
   ever adds or removes a list, and no pass walks the held lists while
   another changes them. A write does not take this lock and neither does
   `subscribe`: a write waits only for its own list, as today.
5. **A pass is: lists first, then tasks.** `State.sync` looks the lists up and
   applies the result, then syncs each list it holds, as today. Within the
   list part the order is: removed lists, then renamed lists, then new lists.
6. **A failed lookup does not stop the task syncs.** It is logged as one
   warning, the lists are kept, and each held list is still synced.
7. **A new list is loaded, not synced.** `store.load` gives its tasks and
   token. A list added in a pass is not synced again in that pass. A list
   that was removed and is given again is a new list.
8. **A new list that can't be loaded** is logged and left out: no `ListAdded`,
   and it is not in `Subscription.lists`. The other new lists are still
   added, and the next sync tries again. This differs from `load_state`,
   where one failing list fails the start, because a running calcify should
   keep serving the lists it has.
9. **The order of `Subscription.lists`** is the order of the store's latest
   successful lookup, without lists that are not held. A held list that the
   lookup did not give comes after those, in the order it had before. Only
   S2 without S3 can have such a list after a pass. Once S3 is merged, a
   lookup that succeeds leaves none.
10. **What is published for a new or removed list is every task in it**, open
    or not, as for any sync. The api keeps mapping only open tasks to events.
11. **A removed list is removed under its own lock.** So a write that the
    server has already accepted is applied and published before the list's
    tasks are deleted, and nothing is published for a list after its
    `ListRemoved`.
12. **A write that waited for a list that was then removed** raises
    `NotFound`, and the store is not called. So does every later write to the
    list, by the checks of phase plan 1.2.
13. **A write to a list the server has dropped, before the next sync.** The
    local copy still holds the list, so it sends the write. What the store
    raises is passed on unchanged: `NotFound` from the fake and from a store
    whose own lookup has seen the list gone, otherwise whatever the server's
    refusal maps to under E2.1's rules. The list stays held until the next
    sync removes it. No story adds a rule here.
14. **The store keeps what it holds about a list that is gone.** `lists()`
    does not drop the sync record or the hrefs of a list that left its
    answer. The first version of this plan dropped them. That is taken out:
    - Once S3 is merged the local copy never syncs a returned list with a
      token from before it went. It loads it (choice 7), and `load` replaces
      everything the store held. Dropping changes nothing the copy can see.
    - Dropping while a store call for the list is in flight needs rules of
      its own for `sync`, `delete`, `load` and `create`. That is new risk
      for no gain.
    - What stays imperfect, and is written in the bead of choice 2: a direct
      caller of `CalDavStore.sync` with a token from before a delete gets
      Stalwart's wrong `DeltaSync`, and the store holds a few stale entries
      for a list that never comes back until calcify restarts. The local
      copy reaches the first only in the case of choice 2.
15. **An unknown name in `exclude_lists` is warned about once.** The store
    remembers which excluded names its last successful lookup found to be no
    calendar. A lookup warns only about a name that is unknown now and was
    not in that set, then replaces the set. So a name is warned about at the
    first lookup, and again only after it has been a calendar in between.
    A failed lookup warns about nothing and leaves the set alone. This goes
    for every lookup, also one the store makes itself for a list it does not
    know. The warning's text does not change.
16. **A subscriber that falls behind.** A new list with more tasks than
    `MAX_PENDING_CHANGES` ends the subscribers, as a large sync does today.
    They subscribe again and get the list in the snapshot.
17. **Which warnings a test counts.**
    - On the fake, only `calcify.state` logs. "Exactly n warnings" means
      every record of level `WARNING` in the test.
    - On a real server, the test clears the captured log after `load_state`
      returns. "No warning" then means no record of level `WARNING` from any
      logger under `calcify.`, the store's included. With choice 15 the
      store's warning about `hidden` falls before that point. No test
      filters the store's logger out to pass.

Not done here: the one queue class for `calcify.api` and `calcify.state` that
E2.3's decisions defer. It needs a story that may touch both packages.

## 5. S1: Warn about an unknown excluded list once, and pin what the store does when lists change

From S2 on, `CalDavStore.lists` is called at every poll. This story makes it
fit for that, and writes down as tests what the store does when a list is
made, renamed, deleted or made again. S2 and S3 rest on those.

**Rules.**

- Choice 15. This is the only change to `store.py`.
- Choice 14. `load`, `sync` and the writes do not change, and `lists()` drops
  nothing the store holds.
- Criteria 5 to 10 are expected to pass before the change to `store.py`
  (section 3). They are in this story because S3 rests on them.

**Acceptance criteria.** Criteria 1 to 4 are tests in
`tests/store/test_lists.py`. Criteria 5 to 10 are tests in
`tests/store/test_list_changes.py`. Unless one names a stand-in, each runs on
the real CalDAV test server through the `caldav_server` fixture, with the
`client` fixture as the other client, and passes on Radicale and on Stalwart.
Every test that deletes a calendar has first made one that stays. No test
asserts the order of `lists()`. Warnings are records of level `WARNING` from
loggers under `calcify.`.

1. With `exclude_lists` naming `erands`, which is no calendar, three calls of
   `lists()` on one store log exactly one warning, and it names `erands`. A
   `create` in a list the store does not manage then raises `NotFound` and
   logs no further warning.
2. After criterion 1's first lookup, the other client makes the calendar
   `erands`: the next `lists()` logs nothing and leaves `erands` out. The
   other client deletes it: the next `lists()` logs one more warning that
   names `erands`, and the one after that logs nothing.
3. On a stand-in server (`stand_in`): a lookup warns about an unknown
   excluded name, the next lookup fails with `StoreError` and logs no
   warning, and the lookup after the server answers again logs no warning.
4. `test_excluded_list_is_left_out_and_an_unknown_entry_is_warned_about`
   passes unchanged, and so does every other test in
   `tests/store/test_lists.py`.
5. A task list made after the store's first `lists()` is in the next
   `lists()`, and `load` of it gives its tasks.
6. After `rename_calendar`, the next `lists()` gives the same id with the new
   name. A `sync` with the token from the `load` before the rename is a
   `DeltaSync` with nothing upserted and nothing removed.
7. After `delete_calendar`, the next `lists()` leaves the list out. `load` of
   it and `sync` of it with the token from before both raise `StoreError`.
   `create` in the list raises `NotFound`, and `update` and `delete` of a task
   loaded from it raise `NotFound`.
8. **Deleted and made again, as the local copy meets it.** A list is loaded
   holding task `old`. The other client deletes the calendar. `lists()` is
   called. The other client makes a calendar at the same segment holding task
   `new`. `lists()` is called. Then, in this order:
   - `load` of the list is a `FullSync` whose tasks are exactly `new`.
   - A `sync` with that load's token is a `DeltaSync` that reports nothing.
   - `update` of the task `old` as first loaded raises `Conflict`, and so
     does `delete` of it.
   - `create` of a task with UID `old` succeeds, and `objects_by_uid` of the
     new calendar has it.
9. A list that stays is not disturbed when another is deleted: with two
   lists loaded and one deleted, after `lists()` a `sync` of the other with
   its token is a `DeltaSync` that reports nothing, and `update` of a task
   loaded from it succeeds.
10. A lookup that fails loses nothing the reads can show. The store is opened
    through a `Proxy` (`tests/support/stand_in`) that keeps serving for the
    whole test, and loads a list holding two tasks. The test sets
    `proxy.intercept` to answer every request with a failing `Reply` or
    `DROPPED`, as `tests/test_startup.py` does, and `lists()` raises
    `StoreError`. The test sets `intercept` back to passing everything on.
    The other client, straight to the real server, changes the summary of one
    of the two tasks. Then a `sync` with the token from the `load` is a
    `DeltaSync` that upserts exactly that task, with the new summary, and
    removes nothing.

Criterion 10 makes no write through the proxy and does not stop it. The
`Proxy` takes no PUT, which `test_an_update_whose_put_fails_is_a_store_error`
relies on, and this epic may not change `tests/support/` (phase plan
section 3). A stopped `Proxy` also cannot serve again at the same port. So no
test here shows that a write works after a failed lookup. That rests on
choice 14 and on the reviewer's rule in section 8: `lists()` drops nothing,
on a lookup that fails as on one that succeeds.

No criterion asks what a `sync` with a token from before the delete gives
after the calendar is made again. The servers differ there (section 3), a
test may not branch on the server, and after S3 the local copy does not make
that call.

**Checks.** The scoped checks, the end gates and the Stalwart gate.

## 6. S2: Publish new and renamed lists at each sync

`State.sync` asks the store for its lists before it syncs them. `Changes` in
`state/subscriber.py` carries a `Change`, not only a `TaskChange`.

**Rules.**

- Phase plan 1.2, "List changes", for a new list and a renamed list, with
  choices 1, 3 to 10, 16 and 17 above.
- The whole pass runs under the pass lock (choice 4).
- A new list: `store.load`, and then, with no `await` between them, the list
  is held, it can be written to, it is in `Subscription.lists`, and the
  subscribers are given `ListAdded` followed by a `TaskAdded` for each task.
- A renamed list: `ListUpdated(before, after)`, and `Subscription.lists` gives
  the new name. A list whose `TaskList` is equal to the held one publishes
  nothing.
- A list the store no longer gives is left as it is in this story: held,
  synced, and its failure logged. Its place in `Subscription.lists` is as
  choice 9 says. S3 removes it.
- A sync that is cancelled while it looks up or loads adds no list and
  publishes nothing for it. It gives the pass lock back.
- An exception that is not a `StoreError` propagates out of `sync`, as today.
- `tests/state/helpers.py`: `WatchedStore` gains exactly this, and no more:
  - It records each `lists` call and each `load` call.
  - It can make the lookup alone raise, so a test can fail the lookup while
    the lists still sync.
  - It can hold the lookup's answer back and release it, as it holds a
    `sync`.
  - It can hold a `load`'s answer back and release it, in the same way.

**Acceptance criteria.** Each is a test in `tests/state/test_lists.py`, on the
fake through `WatchedStore`, unless it names another file. Warnings are
counted as choice 17 says.

1. A list added with `add_list`, holding one open and one completed task
   (`put`): the next `sync` gives a subscriber exactly `ListAdded(list)`, then
   a `TaskAdded` for each of the two tasks. Nothing comes before the
   `ListAdded`.
2. After that sync, a new subscription's `lists` has the new list, and its
   `open_tasks` has the open task and not the completed one.
3. After that sync, `State.create` of a task in the new list returns the
   stored task and publishes `TaskAdded`. Before that sync, the same call
   raises `NotFound` and the store's `create` is not called.
4. An empty new list publishes `ListAdded` alone.
5. The pass that adds a list makes one `load` call and no `sync` call for it.
   The next pass makes one `sync` call for it, with the token of its load,
   and publishes nothing.
6. A list renamed with `rename_list`: the next `sync` publishes exactly
   `ListUpdated(before, after)` with the old and the new `TaskList`. A new
   subscription's `lists` has the new name. The sync after that one publishes
   nothing.
7. A sync with no list change publishes no list change, and calls `lists`
   once.
8. In one pass with a renamed list, a new list and a changed task in a third
   list: the `ListUpdated` comes before the `ListAdded`, and both come before
   the `TaskUpdated`.
9. The lookup raises `StoreError`: the subscriber gets no list change, a new
   subscription's `lists` is what it was, the pass logs exactly one warning,
   which names the lookup, and a task another client changed in a held list
   is still published by that pass. The pass after the lookup works again
   publishes the list change and logs nothing.
10. A new list whose `load` raises `StoreError`: no `ListAdded`, the list is
    not in a new subscription's `lists`, the pass logs exactly one warning,
    which names the list, and a second new list in the same pass is added.
    Once the load works, the next sync publishes the first list's
    `ListAdded` and its tasks and logs nothing.
11. A subscription taken while a new list's `load` is held back does not have
    the list in `lists` or its tasks in `open_tasks`. Once the load is
    released and the sync has returned, it gets `ListAdded` and then the
    `TaskAdded`s. A second subscription, taken after the sync returned, has
    the list in `lists` and its open task in `open_tasks`, and gets no change
    for it.
12. A sync cancelled while a new list's `load` is held back: the list is not
    in a new subscription's `lists`, nothing was published, and the next sync
    adds it once.
13. Two syncs started together with a new list on the store publish one
    `ListAdded` and each of its tasks once, and the store saw one `load` of
    the list.
14. **A pass that adds a list while another syncs tasks.** Pass A is held
    back in the task sync of its first list (`hold`). Another client adds a
    list holding a task. Pass B is started. While A is held back, the store
    has seen one `lists` call. The sync is released. Then: both passes
    return without raising; the subscriber got one `ListAdded` and the
    task's `TaskAdded`; and every list held from the start got one `sync`
    call from each pass (`store.calls`), while the new list got none.
15. While a sync's lookup is held back, `State.change` on a task of a held
    list returns, and a subscription can be taken. Neither waits for the
    lookup.
16. A lookup that raises something other than `StoreError` raises it from
    `sync`, and the next `sync` runs (the pass lock was given back).
17. The order of a new subscription's `lists` is the order the store's
    lookup gave, with a new list where the store has it.
18. A held list that the lookup no longer gives (`remove_list`) is, after
    the sync, last in a new subscription's `lists`, after a list added in
    the same pass, and its tasks are still in `open_tasks`. S3 replaces this
    test with its own criteria 1 and 2.
19. In `tests/state/test_sync.py`,
    `test_an_outage_keeps_the_tasks_and_logs_each_list` expects three
    warnings: the lookup's first, then one for each list in the order held.
    Every other test there passes unchanged.
20. A static check: a `Changes` is assignable to `AsyncIterator[Change]`, and
    `State` is still assignable to `TaskFeed` and `TaskWriter` (typed
    assignments in the test module, which basedpyright checks).

On the real CalDAV test server, in `tests/state/test_lists_caldav.py`, with a
`State` from `load_state` on `open_store` and the list `hidden` excluded, as
in `tests/state/test_write_caldav.py`. They pass on Radicale and on Stalwart.
Each clears the captured log after `load_state` (choice 17).

21. The other client makes a task list with a display name and one task in
    it. `state.sync()` gives the subscriber `ListAdded` with that id and name,
    then `TaskAdded` for the task, and logs no warning. `state.create` of a
    task in the new list then succeeds, and `objects_by_uid` of the calendar
    has it.
22. The other client renames a loaded list. `state.sync()` publishes exactly
    one `ListUpdated` with the old and new names and no task change.
23. The other client makes the calendar `hidden`, and a calendar that holds
    only events. `state.sync()` publishes nothing and logs no warning, and
    `state.create` in either raises `NotFound`.
24. With `hidden` never made, three calls of `state.sync()` log no warning.
    (The store warned about it once, inside `load_state`.)

**Checks.** The scoped checks, the end gates and the Stalwart gate, as
`tests/state/test_lists_caldav.py` uses the `caldav_server` fixture.

## 7. S3: Publish removed lists, and refuse writes to them

**Rules.**

- Phase plan 1.2, "List changes", for a list that went away, with choices 2,
  3, 11 to 14 and 17 above.
- A list the lookup no longer gives is removed under its lock. Then, with no
  `await` between them: the subscribers are given a `TaskDeleted` for each
  task held in it, open or not, followed by `ListRemoved` with the list as
  last held; the list leaves `Subscription.lists`; and its tasks and its lock
  are dropped.
- A removed list is not synced, in that pass or later.
- A write that took a list's lock checks, once it has the lock, that the list
  is still held. If it is not, it raises `NotFound` before the store is
  called. A pass needs no such check: only a pass removes a list, and passes
  do not overlap (choice 4).
- A list with the same id that the store gives again later is a new list: S2
  loads it and publishes `ListAdded` and its tasks.
- A lookup that fails removes nothing (phase plan 1.2).
- `store.py` is not changed (choice 14).

**Acceptance criteria.** Each is a test in `tests/state/test_lists.py`, on the
fake through `WatchedStore`, unless it names another file. Warnings are
counted as choice 17 says.

1. A list holding one open and one completed task is removed with
   `remove_list`: the next `sync` gives a subscriber a `TaskDeleted` for each
   of the two tasks, as last held, then `ListRemoved(list)`, and nothing after
   it for that list.
2. After that sync, a new subscription's `lists` and `open_tasks` have
   neither the list nor its tasks. (S2's criterion 18 goes.)
3. After that sync, `create`, `change` and `delete` on the list raise
   `NotFound`, and no write method of the store is called (`store.writes`).
4. The pass that removes a list makes no `sync` call for it, and neither does
   the next pass. Neither pass logs a warning.
5. A list that was renamed and is then removed is published in
   `ListRemoved` with the name it last had.
6. An empty list that is removed publishes `ListRemoved` alone.
7. A removal, a rename and an addition in one pass are published in that
   order, and before the task changes of the lists that stay.
8. **A write in flight.** With writes held back (`hold_writes`), a `change`
   of a task in the list is accepted by the store. The list is removed with
   `remove_list` and a `sync` is started. A second `change` on the list is
   started. The writes are released. Then: the first `change` returns the
   stored task; the subscriber gets its `TaskUpdated`, then the `TaskDeleted`
   for each task with the first change's result as the task last seen, then
   `ListRemoved`; the second `change` raises `NotFound`; and the store saw
   one write.
9. A subscription taken while the sync of criterion 8 waits for the list's
   lock has the list in `lists` and then gets the changes of criterion 8.
   One taken after the sync has neither. None gets `ListRemoved` for a list
   that was not in its `lists`.
10. The lookup raises `StoreError` while a list is gone from the store: the
    list and its tasks stay, nothing is published for it, and the pass after
    the lookup works again removes it.
11. A write to a list that was removed with `remove_list` before any sync
    raises the fake's `NotFound`, publishes nothing, and leaves the list
    held. The next `sync` publishes the removal.
12. A list removed and then added again with `add_list`, holding another
    task, with a sync after each step: the first sync publishes the
    `TaskDeleted`s and `ListRemoved`, the second `ListAdded` and the new
    task's `TaskAdded`, and the store saw a `load` of the list and no `sync`
    of it in the second. A write to the list then succeeds.
13. A list removed and added again with another task between two syncs is
    one list to the copy: the sync publishes `TaskDeleted` for the old task
    and `TaskAdded` for the new one, and no `ListRemoved` or `ListAdded`.
    (The fake answers the old token rightly. Choice 2 says where a server may
    not.)
14. With every list removed, a sync publishes each removal, a new
    subscription is empty, and a later sync that finds a list adds it.
15. A sync cancelled while it waits for the lock of a list to remove changes
    nothing: the list is held, and the next sync removes it once.
16. **A pass that removes a list while another syncs tasks.** With two lists
    held, pass A is held back in the task sync of the first (`hold`).
    Another client removes the second with `remove_list`. Pass B is started.
    The sync is released. Then: both passes return without raising; pass A's
    sync of the removed list failed and logged one warning, as A's own
    lookup had given the list; the subscriber got the removed list's
    `TaskDeleted`s and one `ListRemoved`; and the list that stays got one
    `sync` call from each pass.

On the real CalDAV test server, in `tests/state/test_lists_caldav.py`. They
pass on Radicale and on Stalwart. Each makes a calendar that stays before the
one it deletes, and clears the captured log after `load_state` (choice 17).

17. The other client deletes a loaded list that holds a task.
    `state.sync()` gives the subscriber `TaskDeleted` for the task and then
    `ListRemoved`, and logs no warning. `state.create` in the list raises
    `NotFound`. A list that stays still syncs: a task the other client adds
    to it is published by the next `state.sync()`.
18. After 17, the other client makes a calendar at the same segment with
    another task. `state.sync()` publishes `ListAdded` and a `TaskAdded` for
    the new task only. A new subscription's `open_tasks` for that list is
    exactly the new task. `state.change` of that task then succeeds. (No
    store change makes this pass: the copy loads a list that is given again,
    and S1's criterion 8 pins that load on both servers.)

**Checks.** The scoped checks, the end gates and the Stalwart gate.

## 8. What a reviewer should hold each story to

- The contract in phase plan 1.2 is the measure: the order `ListAdded` then
  `TaskAdded`s, and `TaskDeleted`s then `ListRemoved`, and that `lists`,
  `open_tasks` and `changes` of a subscription are of one moment.
- Publishing and the change to what is held happen with no `await` between
  them, as `_replace` does today.
- The set of held lists changes only inside a pass, under the pass lock. A
  write never adds or removes a list.
- S1 changes `store.py` for the warning only. A diff that drops records or
  hrefs in `lists()` is outside the plan (choice 14). That covers a lookup
  that fails too: no test can show a write after one (see the note under
  S1-10), so the reviewer reads the failure path of `lists()` for it.
- No story reaches into `State` or `CalDavStore` from a test. The tests see
  what a subscriber, a writer and another client see.
- No test assumes what only one server does: the order of `lists()`, the
  account at `/`, that the only calendar can be deleted, or what a `sync`
  with an old token gives for a calendar made again.
- A test that says "no warning" counts as choice 17 says. It does not pick
  loggers to make the count come out.
- The decisions in `docs/decisions/phase-2/calcify-84c.1.md` hold here too,
  among them: a parametrized test does not branch on its parameter, and a
  caller in `State` that syncs one list picks `_sync_list` or
  `_sync_list_or_log` by what a failed sync must do there.

## 9. Refute findings and how they were handled

Two refute rounds. No finding changes the design or the phase plan.

Round 2 had one finding.

| Finding | Handled |
| --- | --- |
| S1 criterion 10 cannot pass: the test `Proxy` takes no PUT and cannot serve again once stopped | Accepted, in the plan text only. Checked on `origin/main` at `fbfbef0`: the proxy's handler has `do_PROPFIND`, `do_REPORT` and `do_GET` only, and `serving()` closes the socket on exit. S1-10 now keeps the proxy serving and fails the lookup through `proxy.intercept`, then sets it back. The `update` clause is replaced by a read: the other client changes one task straight on the real server, and a `sync` with the load's token is a `DeltaSync` that upserts exactly that task and removes nothing, which shows the record and the hrefs survived. Writing after a failed lookup is not tested. The note under S1-10 says why, and it rests on choice 14 and a reviewer's rule added to section 8. `tests/support/` stays unchanged |

Round 1.

| Finding | Handled |
| --- | --- |
| Calling `lists()` at every poll repeats the store's `exclude_lists` warning every 30 seconds, and the real-server "no warning" criterion can't pass as written | Accepted. Choice 15 is the rule: the store warns about an unknown excluded name once, and again only after the name has been a calendar in between. S1 makes the change and tests it (criteria 1 to 4). Choice 17 says which warnings a test counts. The criteria that count warnings are reworded to it: S2-9, S2-10, S2-19 (the old 17), S3-4 and S3-17 (the old 16). S2-24 checks on a real server that repeated syncs stay quiet with `hidden` missing |
| S1's store change has no effect once S3 is merged; its stated reason and the note on the old S3-17 are wrong | Accepted, by option (a). `lists()` no longer drops records or hrefs (choice 14, which also says what stays imperfect). The claim on the old S3-17 is gone: S3-18 now says no store change makes it pass. S1 keeps the store tests as pins (criteria 5 to 10), and the old criteria 5 and 6 became criterion 8, which follows the path the local copy takes: lookup, lookup, `load`. S1 does not become light, because the first finding gives it a change to `store.py` with a rule worth arguing (section 1) |
| If S1 is kept: forgetting a list while a store call for it is in flight raises `KeyError` or brings the record back | Resolved by removing the cause. Nothing in the store is dropped by `lists()` any more, so `sync`, `delete`, `load` and `create` can't lose their list under them. Section 8 tells the reviewer that a diff which drops them is outside the plan |
| The task-sync loop iterates a dict that another pass may now change; no criterion covers a pass that adds or removes a list while another syncs tasks | Accepted, by keeping overlapping passes and making them simple. Choice 4 is now one lock for the whole pass, so a second pass waits and no pass walks the lists while another changes them. Section 3 says why they are kept: phase 5 puts a push source beside the poll, and an existing test starts two syncs at once. S2-14 and S3-16 are the two criteria asked for. S3's rule that a sync of a removed list does nothing is gone, as a pass can no longer meet one |
| Small gap: S2's criterion needs the lookup held back, which the helper list did not give | Accepted. S2's rules list everything `WatchedStore` gains: recording `lists` and `load` calls, failing the lookup alone, holding the lookup back, holding a `load` back |
| Small gap: the old S2-11 was "either ... or" | Accepted. S2-11 states the one outcome for a subscription taken while the load is held back, and adds a second subscription taken after the sync for the other |
| Small gap: the place in `Subscription.lists` of a held list the lookup no longer gives | Accepted. Choice 9 says it comes after the lists the lookup gave, in its old order. S2-18 tests it for the time before S3, and S3-2 retires that test |
| Small gap: choice 2 is left as a limit and nothing is filed | Accepted. Choice 2 names the bead: its title, type, priority, label, where it hangs and who files it. It also carries the store's side of the limit from choice 14 |
