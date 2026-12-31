# E4.3 History: epic plan

Epic: `calcify-yjc.3` (lane Server). Date: 2026-12-30.

This epic makes `GET /lists/{list}/tasks/{uid}/history` real. Numbers in
brackets are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
[4.2, 5.5, 6.5, 7.3] and the [phase plan](README.md), whose 1.2 and 1.5 are the
contract for the route. The files in `docs/decisions/phase-4/` bind it too;
there are none yet. It is planned against `main` at `b1b4876`, which has the
contract story.

## 1. Stories

| Key | Story | Track |
| --- | --- | --- |
| S1 | Return a task's history | full |

It is one story because the walk, the route and the new `Context` field are
small, and none is of use without the others.

**Files.** Anything else is a finding for triage.

- `src/calcify/api/`: new `history.py`, `tasks.py` (only `task_history` and its
  imports) and `context.py`.
- `src/calcify/app.py`: only what builds the `Context`.
- `tests/`: new `test_api_history.py` and `test_api_history_caldav.py`;
  `test_api_stubs.py`, `test_startup.py`, `conftest.py` and `support/api.py`.

Not `calcify.model`, `calcify.state`, `api/schemas.py`, `phase_tests/` or
`README.md` (section 4).

## 2. How it is built

**The context.** `Context` gains a required field `reader: TaskReader` after
`writer`. `calcify.app` and `tests/conftest.py` pass the state. `serving_tasks`
in `tests/support/api.py` replaces `reader` along with `feed` and `writer`, or a
test would read the history of another copy.

**The walk** is a pure function in `calcify.api.history`. It takes the held
tasks and the named list and UID, and returns the earlier instances as model
tasks. It raises `NotFound` when that list doesn't hold that UID.

- It indexes the tasks once, so a long chain does not search the whole copy at
  each step.
- A predecessor is looked up in the list of the task that names it, and then as
  the first with that UID in the order of the copy.
- A visited task is known by its list and UID together, because two lists can
  hold the same UID. The named task counts as visited from the start.
- An open predecessor is left out of the answer, but its own `prev_uid` is
  followed.

**The handler** calls `Context.reader.tasks()` once, so the whole answer is of
one moment, and stays `async`, because the copy may only be read on the event
loop. It answers a `NotFound` through `answering_refusals`, and turns the tasks
into the response with `wire_task`.

## 3. S1. Return a task's history

Tests run over the in-memory store unless a criterion says otherwise. The tasks
are written by the tests, so neither postpone nor skip is needed.

1. For a chain T4, T3, T2, T1, where each names the one after it, the history
   of T4 is T3, T2, T1. T3 and T1 are completed and T2 is cancelled, and the
   lists alternate. Each entry is the whole task: for one with every field set,
   it equals `wire_task` of the held task, with its list, ETag, status,
   completion time and `prev_uid`.
2. The order is that of the chain: it is the same when the completion times and
   due dates run the other way, and when the copy holds the tasks in another
   order.
3. The named task may be open, completed or cancelled, and is never in the
   answer. The history of T2 is T1 alone, without the later T3 and T4.
4. The answer is 200 with `[]` for a task with no `prev_uid`, and for one whose
   predecessor the copy doesn't hold. A missing predecessor further back ends
   the answer there, with the tasks before the gap in it.
5. The walk goes on through a predecessor of another template, and through one
   with no template.
6. An open predecessor is left out, and the finished one before it is listed.
7. For a UID held in two lists:
   - the one in the list of the task that names it is used, also when the other
     list comes first in the copy;
   - when neither is in that list, the one in the first list of the copy is
     used, and the walk goes on from that one's own `prev_uid` and list;
   - a predecessor in another list with the same UID as the named task is
     listed, because it is a different task.
8. The request ends, and lists no task twice, for: a task that names itself
   (`[]`); two finished tasks that name each other (the other one alone); and a
   chain that leads into a loop further back (each task of the loop once).
9. 404 for an unknown list, for an unknown UID, and for a UID that only another
   list holds.
10. A chain of 2,000 tasks is returned whole.
11. The history follows the copy. After T4 is completed through the API and T5,
    which names it, is created, the history of T5 starts with T4. After another
    client deletes T3 and the copy syncs, the history of T4 is `[]`.
12. Reading a history writes nothing and sends nothing to a subscriber of the
    copy. With a store that fails every call after the load, it is still 200.
13. Without a session, and with a dead one, the answer is 401, also for an
    unknown task.
14. On a real CalDAV server: a chain across two lists, written by direct
    requests with a completed and a cancelled `VTODO` in it, is returned in
    order with those lists and statuses, and with the server's ETags.
15. In the running app the reader is the same local copy as the feed and the
    writer. A test in `tests/test_startup.py` checks this on the attached
    `Context`.
16. The route's case moves from `CASES` to `IMPLEMENTED` in
    `tests/test_api_stubs.py`, and `test_a_route_has_its_shapes` gains a case
    for it: no header, no body, and a 200 that is an array of `Task`. The tests
    of the other task routes pass unchanged.

Because the story adds a test on the CalDAV server, the Stalwart end gate
applies. The phase test keeps its marker, which E4.2 removes.

## 4. Choices made here

- **The walk is in `calcify.api`, not `calcify.model`.** Only this route uses
  it, and only the Domain lane changes the model.
- **No limit and no paging.** Neither the design nor the phase plan has one, and
  a chore done every day for five years has fewer than 2,000 instances.
- **`README.md` is left alone.** Its Status paragraph names postpone, skip and
  history as stubs in one sentence. E4.1 runs beside this epic, and the phase
  plan (section 3) lets the two share only `api/tasks.py` and
  `tests/test_api_stubs.py`. Section 5 hands it on.

## 5. Handed on

Both go to E4.2, which starts after this epic and E4.1 have merged. Neither
blocks the story.

- The README's Status paragraph should say that history is implemented, when
  E4.2 replaces the last stub.
- The docstring of `TaskReader` in `src/calcify/model/ports.py` says "Used by
  the reactor". The api uses it too now. E4.2 edits that file for
  `TaskWriter.sync`.
