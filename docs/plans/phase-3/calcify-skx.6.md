# E3.6 Built-in rules: epic plan

Epic: `calcify-skx.6` (lane Domain). Date: 2026-12-30.

This epic makes un-completing an instance take back the follow-ups nobody has
touched, and shows that a chore stops when its open instance is deleted or
cancelled. Numbers in brackets are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
[6.7, 7.2] and the [phase plan](README.md), whose 1.4 and 1.5 are the contract
for all of it. The files in `docs/decisions/phase-3/` bind it too. It is planned
against `main` at `8f397c9`, which has E3.1 to E3.5, E3.8 and the phase test.

## 1. Stories

S2 is stacked on S1.

| Key | Story | Track |
| --- | --- | --- |
| S1 | Un-completing deletes the untouched follow-ups | full |
| S2 | Test that deleting or cancelling an instance stops its chore | light |

**Files.** Anything else a story needs is a finding for triage.

- S1: `src/calcify/reactor/` (`actions.py`, `reactor.py`, `steps.py`,
  `happened.py`, `__init__.py`, and a new module for the kept ETags if that
  reads better), `tests/reactor/`, `tests/test_startup.py`, and the Status
  paragraph of `README.md`, which S1 makes untrue.
- S2: `tests/reactor/` and `tests/test_startup.py`. No source file.

Not `calcify.state`, `calcify.store`, `calcify.db`, `calcify.api`,
`calcify.model`, `calcify.app` or `phase_tests/`. `POST .../reopen` exists since
phase 2 and does not change: the reopening it writes reaches the reactor as a
change published by `State` [8]. The app already gives `TaskActions` the writer
and the reader, so nothing is wired there either.

**What is there already.** `what_happened` gives `Reopened`, and `Reactor`
ignores it. `Step` takes no `completion` for an un-completing. Such a step does
not hold the checkpoint back. `tests/reactor/test_reactor.py` shows that
deleting and cancelling ask the actions for nothing.

## 2. S1: Un-completing deletes the untouched follow-ups

### Keeping the ETags

`TaskActions` remembers, in memory only, each instance it created: its list and
UID, the ETag calcify last wrote, and the completion it was created for. The
ETag comes from the task that the writer returns, never from the copy
afterwards, which may already have someone's edit.

| Write | The kept ETag |
| --- | --- |
| A Create that stores the task | Kept from the stored task |
| A Create that finds its UID held, ends in `Conflict`, or fails | Not touched. If there is none, the follow-up is kept on un-completing |
| An Update of an instance that was at the kept ETag | Moves on to the stored task's |
| An Update of an instance at another ETag, or with none kept | Not touched. Moving it on would hide a person's edit |

An Update with `if_match=None` may be made again to a newer version, so "was at
the kept ETag" is asked of the task that the last call of its `change` function
was given.

E3.7 needs the last two rows too, so that rule is written once, where a template
edit can use it.

### The rule

On a `Reopened`, the reactor reads the template the instance names. If it is
gone, nothing happens (phase plan, 1.4). Otherwise it asks for the deletes and
runs each as a `Step` without a completion. The `Actions` protocol of
`reactor.py` gets a second method for that, so the reactor still knows no
writer.

There is one delete for each open instance in the copy, in any list, whose
`prev_uid` is the reopened instance and that is at its kept ETag. The delete
sends that ETag. Each try works out again whether to delete:

| Found at a try | Then |
| --- | --- |
| The follow-up is gone, finished, or at another ETag than the kept one | Over, with no write |
| The instance is completed again with the completion the follow-up was created for | Over, with no write |
| The delete works | Over, and the ETag is forgotten |
| `Conflict`: the server refused it, or the copy has moved on | Over. The follow-up stays [6.7] |
| `StoreError` | It waits, by the failure rule (phase plan, 1.5) |

**Why the second row.** A UID is derived from the completion time, in whole
seconds. If a delete waits and the instance is completed again with the same
time, the trigger finds the UID held and creates nothing. A delete made after
that would remove the only follow-up and stop the chore. "The same completion"
is the comparison that `Reactor._still_completed` already makes before a retry,
and both use one function. When the instance is completed again at another time,
the new follow-ups have new UIDs, and the waiting delete still removes the old
ones.

The tests run a real `Reactor` with `TaskActions` on a real `State` over the
in-memory store, except where a criterion names a CalDAV server.

Acceptance criteria:

1. An instance whose trigger made two follow-ups, in two lists, is reopened.
   Both are deleted, on the server and in the copy. This holds for a reopening
   by a write through `State` with no sync after it, and for one that a sync
   brings.
2. Nothing else is deleted or written: the reopened instance, follow-ups of
   another instance, open instances of the same template with another or no
   predecessor, one-offs, and an open task that names the instance as its
   predecessor but that calcify did not create.
3. A follow-up stays, unchanged, if since its creation it was edited through
   `State.change` as the API does, edited by another client, completed,
   cancelled, or moved to another list. The untouched follow-up beside it is
   deleted. The follow-ups of a completed follow-up stay too.
4. A follow-up edited on the server while the copy still has the old version:
   the delete is refused, the follow-up stays with the edit, no step waits, and
   nothing is logged as a warning or an error. The next complete pass makes no
   further delete.
5. A follow-up that nobody touched but that an Update action changed is deleted.
   This holds for an Update of the same trigger and for one of another
   instance's trigger, and after two Updates in a row.
6. An Update does not make an edited follow-up look untouched. It stays when the
   edit was in the copy before the Update, and when the Update was refused once
   because of it.
7. An Update that changes nothing leaves the follow-up deletable.
8. Follow-ups made by an earlier reactor are kept: a second `TaskActions` and
   `Reactor` on the same tasks delete nothing, also after a start that ran the
   trigger again and found the UIDs held. Completing the instance again at
   another time leaves two open of each [6.7].
9. A follow-up whose create was stored but whose answer was lost is kept. So is
   one whose create ended in `Conflict`.
10. Completing again after an un-completing makes new follow-ups. With another
    completion time they have new UIDs. With the same one, the same UID is
    created once more. Un-completing a second time deletes the new ones.
11. A delete that raises `StoreError` does not stop the other one. It is made at
    the next pass, and does not keep that pass from saving the checkpoint. If
    the server had deleted the follow-up and only the answer was lost, the next
    pass ends the step with no warning.
12. A waiting delete, when the instance is completed again before the next pass:
    - With the same completion time, one with a time and one without: the
      follow-up stays, no second one is made, and a later un-completing deletes
      it.
    - With another time: the old follow-up is deleted and the new one stays.
13. A follow-up edited, or changed by an Update, while its delete waits: the
    edited one stays, and the one only the Update changed is deleted.
14. With a create still waiting, un-completing deletes the follow-up that was
    made, and the waiting one is never made.
15. A completion and its un-completing that are both in the queue before the
    reactor handles either leave no follow-up.
16. Un-completing an instance whose template is gone, a one-off, and an instance
    that lost its template when it was reopened delete nothing. So does a
    completed instance that is cancelled, and a cancelled one that is reopened.
    Un-completing does not undo an Update: the instances it changed keep the new
    values.
17. An error while the deletes are worked out is logged and does not stop the
    next change. Log lines name tasks by UID and hold no title, note, tag or
    assignee.
18. On the CalDAV test server, in `tests/test_startup.py`, with a poll interval
    of 60 seconds: "Start" is completed through the API and both follow-ups are
    on the server. "Empty" is then renamed by a direct write. "Start" is
    reopened through the API. Within 5 seconds the open follow-up of Start is
    gone from the server. "Empty" is still there with its new title, once a
    fresh `/events` snapshot shows that title. The snapshot is the signal that
    the refusal was handled, because the copy syncs the list only after it.
19. The README's Status paragraph says that un-completing removes the follow-ups
    nobody has changed, except those made before the last restart, and that
    template edits do not reach open instances yet.
20. `uv run pytest phase_tests` passes with the phase 3 marker in place. Run
    once with `--runxfail`, the phase 3 test gets through step 9 and stops at
    step 10, which needs E3.7. S1 owns an earlier stop that calcify causes.

The Stalwart end gates apply to S1.

## 3. S2: Test that deleting or cancelling an instance stops its chore

Nothing has to be built for "calcify creates nothing" [6.7], nor for "not
running", which a client sees when no open task carries the template's id (phase
plan, 1.7). This story pins both with the real actions, as the existing reactor
test uses a fake. If a test shows a bug in the reactor, that is a finding for
triage: the fix is not light work.

Acceptance criteria:

1. In memory, with a template that creates itself: its open instance is deleted
   through `State.delete`, deleted by another client, or cancelled by another
   client. After two further complete passes no instance was created, and the
   store saw no write but the delete itself. The cases cover an instance with no
   predecessor and one that is a follow-up.
2. The same holds after a second reactor starts from the saved checkpoint, once
   a pass that began after the completion has saved it.
3. Stopping one of two open instances of a template leaves the other, and
   completing that one still makes its follow-up.
4. On the CalDAV test server, in `tests/test_startup.py`: "Start" is completed
   and both follow-ups are there. Once a checkpoint later than that completion
   is saved, the new Start is deleted through the API and Empty is cancelled by
   a direct write. When a snapshot has neither, and a checkpoint later than that
   has been saved, the server holds no task that it did not hold before. Empty
   is still there and is cancelled.
5. After that, a fresh `/events` snapshot has both templates and no task of
   either, which is "not running". `POST /templates/start/instances` is 201. The
   server then holds one open instance of Start, without `X-CALCIFY-PREV`, and a
   fresh snapshot has it.

The Stalwart end gates apply to S2.

## 4. Choices made here

- **A follow-up moved to another list is kept.** The ETag is kept for the list
  and the UID together. A move is a change by a person, and the ETag of the copy
  in the other list was never calcify's.
- **A refused delete is not a warning.** It is the rule working as the design
  describes it.
- **A waiting delete goes on after the template is deleted.** The template is
  checked once, when the instance is reopened, as for a trigger.
- **The kept ETags are not cleaned up,** except by a delete. There is one short
  entry for each follow-up made since the start, which for a household is a few
  thousand a year.
- **Two limits, both on the safe side or tiny.** A create whose answer was lost
  gives no ETag, so its follow-up is kept. And the store reads a task back just
  after writing it, so an edit by another client between those two requests
  would count as calcify's version.
- **A reopening the reactor never sees deletes nothing.** That is one missed
  while it fell behind or while calcify was stopped, as the E3.4 plan settles,
  or a completed instance that is deleted in one list and appears open in
  another.

## 5. Handed to later epics

- **E3.7** moves the kept ETag on when a template edit changes an untouched
  follow-up, by S1's rule. It tests that un-completing deletes a follow-up that
  only a template edit changed.
- **E3.10** tests un-completing on a real server for what its list in the phase
  plan names: a server that is down when the rule runs, a follow-up edited in
  another client that the copy already knows of, an instance completed before a
  restart, and a deleted chore that stays stopped after one. `Proxy` in
  `tests/support/stand_in.py` still takes no DELETE. A test that passes or holds
  one through it has to add that.
