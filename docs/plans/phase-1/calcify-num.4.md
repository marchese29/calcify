# E1.4 Local copy and change feed: epic plan

Epic: `calcify-num.4` (lane Storage). Date: 2026-12-29.

`calcify.state` holds every task in memory and tells subscribers what changed.
`calcify.sources` decides when it syncs. Nothing here writes to CalDAV. Numbers
in brackets are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
and the [phase plan](README.md). It implements `TaskFeed` and uses `TaskStore`,
both in phase plan 1.2 and not repeated here.

## 1. Stories

Two stories, stacked in this order.

| Key | Story | Track | Stacked on |
| --- | --- | --- | --- |
| S1 | Hold every task in a local copy and publish changes | full | main |
| S2 | Poll the server for changes | full | S1 |

**Files.**

| Story | May touch |
| --- | --- |
| S1 | `src/calcify/state/`, `tests/state/` |
| S2 | `src/calcify/sources/`, `tests/sources/` |

Nothing here touches `calcify.app`, `calcify.api`, `calcify.model`,
`calcify.store` or `tests/support/`, and there are no new dependencies. A test
that needs a slower or more talkative store than `InMemoryTaskStore` wraps or
subclasses it in its own test package.

## 2. Interfaces

```python
# calcify.state: exports exactly these
MAX_PENDING_CHANGES = 1000


async def load_state(store: TaskStore) -> State: ...


class State:  # satisfies TaskFeed
    async def sync(self) -> None: ...
    def subscribe(self) -> AbstractAsyncContextManager[Subscription]: ...


# calcify.sources: exports exactly these
class ChangeSource(Protocol):
    async def run(self, sync: Callable[[], Awaitable[None]]) -> Never: ...


class Polling:  # satisfies ChangeSource
    def __init__(self, interval_seconds: float): ...
```

- `load_state` is the only way to get a `State`, so one that isn't fully loaded
  can't exist. That is what lets E1.8 promise that no snapshot is partial.
- `run` goes on until it is cancelled. E1.8 passes it `state.sync`. Taking a
  callable lets the timing be tested without a store.
- Everything runs on one event loop. Nothing here is thread-safe, and it
  doesn't need to be.

## 3. The local copy (S1)

**Loading.** `load_state` asks the store for the lists, then loads each. Any
`StoreError` is raised to the caller. The set of lists stays fixed after that
(phase plan 1.3); E2.5 changes it.

**What is held.** For each list, every task by UID, completed and cancelled ones
too, and the token of the latest result. The key is the list and the UID, so
one UID in two lists is two tasks [4.2].

**Syncing.** `sync` takes the lists one after another and passes each list's
latest token.

- Calls don't overlap. One made while another is running waits, then does its
  own sync, because the server may have changed since the first one asked.
- A `StoreError` from one list is logged as a warning with the list id and the
  error. That list keeps its tasks and its token, and the others still sync.
  `sync` doesn't raise it.
- Any other exception is a bug and is raised.
- A sync that is cancelled leaves each list as it was before or as it is after,
  never in between.

**Working out changes.** One rule serves both kinds of result. Work out what the
list holds afterwards, by UID: for a `FullSync` its tasks, for a `DeltaSync` the
held tasks without `removed` and with `upserted` put in. Then compare it with
what is held now:

| Now | After | Change |
| --- | --- | --- |
| Absent | Present | `TaskAdded` |
| Present | Present, and not equal | `TaskUpdated`, with both |
| Present | Present, and equal | None |
| Present | Absent | `TaskDeleted`, with the task as held |

- Tasks are compared whole, ETag included. A change to only the ETag is
  published, because clients send it back in `If-Match` [7.2].
- An equal task publishes nothing, so a full reload after a refused token is
  silent for everything that didn't change.
- Within a list, deletions are published before additions and updates.
- Changes describe every task, open or not. Narrowing to open tasks is E1.7's.

**One moment.** Replacing a list's tasks and token, and handing the changes to
every subscriber, happen with no `await` in between. So does taking `lists`,
`open_tasks` and the start of `changes`, when the subscription is entered. That
gives the contract's "no change is missed or repeated". Subscribing never waits
for a sync that is under way.

**Subscribers.**

- Each has its own queue of at most `MAX_PENDING_CHANGES` changes. One that
  would go over it is ended: what is queued is dropped, and its `changes` stops
  at the next step. No other subscriber and no sync is held up by it.
- One sync that changes more than that many tasks ends every subscriber, since
  they get no chance to read in between. They reconnect and get a snapshot,
  which is cheaper than that many events.
- Leaving the context ends `changes` too, and `State` forgets the subscriber.
- **`changes` must survive a cancelled wait.** E1.7 will wait for the next
  change with a timeout, to send its 20-second comment. If that wait is
  cancelled, the next one must work and no change may be lost. An async
  generator can't do this: the cancellation finishes it, and the stream would
  end after 20 quiet seconds (checked, section 6). Use a small iterator class
  over `asyncio.Queue`.

## 4. Polling (S2)

- `run` waits the interval, syncs, and repeats. It waits first because
  `load_state` has just loaded everything.
- The interval runs from the end of one sync to the start of the next. Syncs
  never overlap, and a slow server is never polled back to back.
- An exception from `sync` is logged with its traceback, and polling goes on.
  Otherwise one bug would leave calcify serving old tasks for good, with
  nothing to show for it. Cancellation is not caught.

## 5. Acceptance criteria

Tests use only the names in section 2 and the contract's types, and no private
attributes. They drive the server side with `InMemoryTaskStore` unless a
criterion says otherwise.

### S1. Hold every task in a local copy and publish changes

1. `State` type-checks where a `TaskFeed` is expected, without a cast or
   ignore.
2. After `load_state`, a subscription's `lists` are the store's lists, and its
   `open_tasks` are exactly the open tasks of all of them, ETags included.
   Completed and cancelled tasks are left out.
3. `load_state` raises `StoreError` when the store is unreachable, and when
   only the second of two lists fails to load.
4. After one add, one edit and one delete, `sync` publishes exactly one
   `TaskAdded`, one `TaskUpdated` with the task before and after, and one
   `TaskDeleted` with the task as last seen. The deletion comes first.
5. Changes to tasks that aren't open are published: a completed task that is
   reopened gives a `TaskUpdated` whose `before` is the completed task, and
   deleting a cancelled one gives a `TaskDeleted`.
6. A sync with nothing changed publishes nothing. When only a task's ETag
   changed, it publishes a `TaskUpdated`. When a `DeltaSync` names a task equal
   to the one held, it publishes nothing.
7. After `refuse_tokens`, `sync` publishes only the real differences, for one
   add, one edit and one delete among tasks that didn't change.
8. The same UID in two lists is two tasks: deleting one publishes a deletion
   for its list only, and the other stays in `open_tasks`.
9. Every `sync` passes the store the token of that list's latest result, over
   at least three syncs. Shown with a recording store.
10. While the store is unreachable, `sync` returns without raising, publishes
    nothing, keeps `open_tasks` as they were, and logs one warning per list
    naming it. Once it is reachable, `sync` publishes what changed during the
    outage.
11. With two lists of which the first fails, a change in the second is still
    published. An exception that isn't a `StoreError` is raised by `sync`.
12. A second `sync` called while the first waits on the store starts no store
    call until the first has finished, and then syncs. Each change is published
    once.
13. Subscribing while a sync waits on the store succeeds at once. A change that
    sync brings is then in `changes` and not in `open_tasks`. A subscriber that
    enters after it has it in `open_tasks` and not in `changes`.
14. A sync cancelled while it waits on the store changes nothing, and the next
    `sync` publishes the changes once.
15. Two subscribers each get every change. One that has left gets no more: its
    `changes` ends.
16. Waiting for a change with a timeout that expires, and then waiting again,
    gives the next change. None is lost or repeated.
17. A subscriber with `MAX_PENDING_CHANGES` unread changes still gets them all.
    With one more, its `changes` ends, also if it is never read until then. A
    second subscriber that kept up gets every change, and a new subscription
    has the current state.

### S2. Poll the server for changes

1. `Polling` type-checks where a `ChangeSource` is expected, without a cast or
   ignore.
2. With a long interval, `run` doesn't sync straight away. With a short one, it
   syncs again and again.
3. When a sync takes longer than the interval, no two overlap, and a full
   interval passes between the end of one and the start of the next.
4. When `sync` raises, the error is logged with its traceback and the next sync
   still happens.
5. Cancelling `run` ends it with `CancelledError`, both while it waits and while
   a sync is running. The running sync is cancelled as well.
6. Against a real CalDAV server, with `caldav_server`, `open_store`,
   `load_state` and `Polling` together: an add, an edit and a delete written
   over plain HTTP arrive on a subscription as the three matching changes. The
   test waits for them with a limit of its own, passes unchanged with
   `--caldav-server=stalwart`, and the implementer puts that result in the PR.

Timing tests assert order and lower bounds, never that something was fast. A
wait for something to happen has a generous limit, so a slow CI machine can't
fail it.

## 6. What was checked for this plan

A throwaway run on Python 3.15.3 on 2026-12-29:

- Cancelling a wait on an async generator over an `asyncio.Queue` ends the
  generator: the change put in afterwards was never delivered. An iterator class
  over the same queue delivered it.
- `asyncio.Queue.shutdown(immediate=True)` ends such an iterator, both when it
  still has changes queued and when it is already waiting.

## 7. Risks and notes for later epics

- **A token whose history Stalwart has lost** may hide a deletion until calcify
  restarts (E1.3 plan, section 7). No periodic full load is built here, because
  nothing has shown it happens. If E0.1 (`calcify-3xr.1`) confirms it, `State`
  needs a rule for one; the comparison in section 3 already handles its result.
- **A deleted list** logs a warning on every poll on Radicale, and its tasks stay
  until calcify restarts. E2.5 handles lists that go away.
- **A task moved to another list** is published as a deletion in one and an
  addition in the other, in the order the lists are synced. Nothing links the
  two.
- **E1.7** ends the event stream when `changes` ends, and may wait on it with a
  timeout.
- **E1.8** calls `load_state` before serving, treats its `StoreError` as a failed
  startup, runs `Polling(config.caldav.poll_interval_seconds)` as a task with
  `state.sync`, and cancels it before closing the store. It should also check
  that open event streams don't hold up shutdown: `State` doesn't end
  subscriptions by itself.
- **E2.1** adds writes to `State`. A write that lands while a sync is waiting on
  the store must not be undone by that sync's older answer.
- **E3.4**: the reactor can't use a subscription that may be ended for falling
  behind, because a missed completion would never fire.
- **E5.1** adds a second `ChangeSource`. `sync` already allows calls from
  several places.

## 8. Choices made here

- **`sync` handles `StoreError` itself.** The contract says what happens after
  one, so no change source has to.
- **Lists sync one after another.** A sync of an unchanged list is one short
  request, and a household has few lists. Running them together would add
  failure cases to save little.
- **A subscriber that falls behind loses its backlog at once.** It must take a
  fresh snapshot anyway, so delivering the rest first is wasted work.
- **1,000 pending changes.** Far more than normal use between two reads, and
  small in memory. It is a constant, not a setting.
- **`ChangeSource` lives in `calcify.sources`, not in `calcify.model.ports`.**
  Only `calcify.app` uses it, and the phase plan's contract doesn't list it.
