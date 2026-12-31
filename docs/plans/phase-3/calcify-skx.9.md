# E3.10 Chore scenarios end to end: epic plan

Epic: `calcify-skx.9` (lane Ops). Date: 2026-12-30.

This epic tests the finished chores on a real CalDAV server where the phase test
can't: a stop at an exact moment, a server that is down, and what a restart
forgets. Numbers in brackets are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
[5.6, 6.2, 6.6, 6.7] and the [phase plan](README.md), whose section 3 lists what
the epic covers. The files in `docs/decisions/phase-3/` bind it too. It is
planned against `main` at `0c81c4b`, which has every other epic of the phase.

## 1. Stories

Each is stacked on the one before.

| Key | Story | Track |
| --- | --- | --- |
| S1 | Share the helpers that run calcify as a process | light |
| S2 | Test chores across a stop and a restart | full |
| S3 | Test chores through an outage of the CalDAV server | full |

**Files.** Only `tests/`. The one exception is the phase plan's: a bug that a
scenario finds is fixed in the module that has it, in the same story, with a
unit test beside that module's others. If the fix would contradict the design or
the phase plan, it is escalated. No story changes `phase_tests/`, CI or the
README, and both CI jobs already run everything in `tests/`.

## 2. What is there already

| Asked for | Covered by | Left for this epic |
| --- | --- | --- |
| The dishwasher example, completed by a direct write [6.2] | Phase test, steps 2 to 4; `test_completing_a_chore_creates_its_follow_ups_once` | Nothing |
| The same poll twice | Phase test, step 5; the same test | Nothing |
| A stop between a trigger's two writes | Phase test, step 13, but not at a chosen moment; in memory in `tests/reactor/` | S2 |
| Un-completing after a restart | In memory only | S2 |
| A deleted chore stays stopped after a restart | Phase test, steps 12 to 16, among much else | S2, by itself |
| A follow-up edited elsewhere is kept | `test_reopening_through_the_api_removes_only_the_untouched_follow_up`, where the copy does not know of the edit | S3, where it does |
| A server that is down for a trigger, an un-completing or an edit | In memory only | S3 |

`tests/test_startup.py` has most of the tools: it runs calcify under uvicorn,
puts a `Proxy` between it and the server, sets up the dishwasher example, and
reads the saved checkpoint. `Proxy` takes no DELETE yet.

## 3. S1: Share the helpers that run calcify as a process

Nothing new is tested. This story keeps the move out of the diffs of S2 and S3.

- The helpers of `tests/test_startup.py` that run calcify, wait, sign in and read
  a snapshot or the checkpoint move to a module in `tests/support/`. Those of the
  dishwasher example (`Chores`, `add_chores`, `follow_ups` and the like) move
  too, to the same module or one of their own. The fixtures `port`, `settings`,
  `dav` and `proxy` move to `tests/conftest.py`. A module that has its own
  fixture of such a name keeps it.
- The tests of what chores do move to a new `tests/test_chores.py`: the seven
  from `test_completing_a_chore_creates_its_follow_ups_once` to
  `test_the_due_day_is_a_day_in_the_timezone_of_the_config`. Tests of the
  lifespan stay, also the ones that use a chore. The rule in
  `docs/decisions/phase-3/calcify-skx.5.md`, that a test waits for the first
  checkpoint before it completes anything, goes with them.
- `Proxy` in `tests/support/stand_in.py` passes on DELETE. `intercept` is given
  the request (method, path and body) and not only its body, because a DELETE
  has none. Passing a request on to the real server becomes a method that an
  `intercept` can call itself, so that a test can let a write through and
  withhold the answer. The tests that set `intercept` follow the new shape.

Acceptance criteria:

1. The tests collected from `tests/test_startup.py` and `tests/test_chores.py`
   together have the same names and parameters as those of
   `tests/test_startup.py` before. No body of a test changes except for imports
   and the argument of `intercept`.
2. No helper is defined twice, and no test module imports from another.
3. Through a `Proxy`, a DELETE with the current `If-Match` removes the object on
   the real server, and one with a stale `If-Match` gives 412 and removes
   nothing. A small test shows it.
4. The `intercept` of a DELETE sees its method and path. One that passes the
   request on and then gives `DROPPED` leaves the object deleted and the
   connection closed without an answer. The same test or one beside it shows it.
5. Nothing under `src/` changes.

The Stalwart end gate `uv run pytest --caldav-server=stalwart` applies.

## 4. Rules for the scenarios of S2 and S3

- They go in `tests/test_chores.py`, run calcify as a process, and use the
  dishwasher example: `first`, an instance of "Start", whose completion creates
  the next "Start" in one list and then "Empty" in another.
- "Completed", "reopened", "edited" and "deleted" are direct CalDAV writes, as
  another client makes them, unless a criterion says otherwise.
- Results are read from the server by a direct request, not from calcify. What
  the test's own client does never goes through the proxy.
- A test never sleeps to show that nothing happened. It waits for a checkpoint
  saved later than the thing in question, as the decisions file of E3.5 says.
  Checkpoints are whole seconds, so "later" is a different value.
- A moment is chosen by holding or dropping a request in the proxy, never by
  timing.
- These tests may pass at once, as the behavior is built. So the implementer
  breaks the rule each one guards, sees the test fail, puts the code back, and
  says in the report what was broken. The criteria name what to break.

## 5. S2: Test chores across a stop and a restart

Acceptance criteria:

1. **A stop exactly between the two writes [5.6].** `first` is completed. The
   proxy lets the create of "Start" through and holds the create of "Empty".
   While it is held, the server has one follow-up of "Start" and none of
   "Empty". Calcify is stopped, once by SIGTERM and once by SIGKILL, and the
   held write never reaches the server. After a start with the same config and
   database, the server gets the "Empty". Once a later checkpoint is saved it
   holds exactly one open follow-up of each, and that of "Start" has the UID and
   the ETag it had before the stop. *Break: a random UID for a follow-up.*
2. **A stop after the second write, before its answer.** As 1, but the create of
   "Empty" is stored and its answer withheld, and calcify is killed with
   SIGKILL. After the restart and a later checkpoint there is exactly one
   follow-up of each, with the UIDs and ETags of before. *Break: the same.*
3. **Un-completing after a restart [6.7].** `first` is completed and followed
   up, a checkpoint later than the completion is saved, and calcify is stopped
   and started. `first` is then reopened. Once calcify's snapshot has it open
   and a later checkpoint is saved, both follow-ups are on the server with their
   ETags unchanged. `first` is completed again, with another `COMPLETED` time.
   There are then exactly two open follow-ups of each template.
4. **Only the new ones are taken back.** Going on from 3, `first` is reopened
   again without a restart. The two follow-ups of the second completion are
   deleted, and the two from before the restart stay. *Break: un-completing that
   ignores the kept ETags.*
5. **A stopped chore stays stopped [6.7].** `first` is completed and followed
   up, and a checkpoint later than the completion is saved. The next "Start" is
   deleted, once while calcify runs and once while it is stopped. After a start
   and a later checkpoint, the server holds no open "Start", and "Empty" is as
   it was. *Break: a start that runs every completed instance and ignores the
   checkpoint.*

Criteria 3 and 4 may be one test. The Stalwart end gate
`uv run pytest --caldav-server=stalwart` applies.

## 6. S3: Test chores through an outage of the CalDAV server

**An outage** is every request of calcify's dropped without an answer. It has to
begin after calcify has seen what it must react to, because a completion that
calcify can't see triggers nothing. So for a trigger and an un-completing it
begins at calcify's first write, a PUT or a DELETE. That write is either lost or
stored with its answer lost. For a template edit it begins before the `PATCH`,
which needs only the database.

It ends once calcify has tried the write, failed a poll, and then tried the
write again and failed. A second request alone does not show a second try, as the
HTTP library may repeat one.

Acceptance criteria:

1. **A trigger.** `first` is completed and the outage begins at the first
   create, once with that write lost and once with it stored and its answer
   lost. No checkpoint is saved during the outage. Afterwards, once a later
   checkpoint is saved, the server holds exactly one open follow-up of each
   template. "Empty" is due 4 hours after the `COMPLETED` time, not after the
   outage. *Break: a step that is dropped when it fails.*
2. **An un-completing [6.7].** `first` is completed, followed up and reopened,
   and the outage begins at the first delete, once with it lost and once with it
   done and its answer lost. Afterwards both follow-ups are gone and `first` is
   open. *Break: as in 1.*
3. **An edit during the outage is kept [6.7].** As 2 with the first delete lost,
   but another client renames "Empty" on the server during the outage.
   Afterwards the next "Start" is gone, and "Empty" is there with its new title.
   *Break: a delete that sends the ETag the copy now holds without comparing it
   with the kept one.*
4. **A template edit [6.6].** "Empty" has an open instance without a due date and
   applies edits. During the outage a `PATCH` gives it a new title, a schedule and
   an alarm, and is answered 200. Another client adds a `LOCATION` to the
   instance on the server during the outage. Afterwards the instance has the
   new title, a `DUE`, a `VALARM` and that `LOCATION`. *Break: as in 1.*
5. **A follow-up edited elsewhere, which calcify knows of [6.7].** There is no
   outage. `first` is completed and followed up, and "Empty" is renamed. Once
   calcify's snapshot has the new title, `first` is reopened. The next "Start" is
   deleted. "Empty" stays with its new title and its `X-CALCIFY-PREV`, also once
   a later checkpoint is saved. *Break: as in 3.*
6. In every case of 1 to 4 the same calcify process runs from start to end, and
   the log has no traceback.

The Stalwart end gate `uv run pytest --caldav-server=stalwart` applies.

## 7. Choices made here

- **The scenarios are in `tests/`, not in `phase_tests/`.** They reach into the
  proxy and the checkpoint, and the phase test must never import `calcify`.
- **An outage is dropped connections, not a stopped server.** Calcify can't tell
  the two apart, it works the same on Radicale and Stalwart, and the test can
  still read the server.
- **Giving up after 10 tries is not repeated here.** `tests/reactor/` covers it,
  and an outage long enough to show that it does not count would add many
  polls to every run.
- **The known limits of the phase plan (section 4) are not tested,** except
  un-completing after a restart, which the phase plan asks for. A follow-up that
  comes back because calcify stopped before the checkpoint had passed is
  accepted, so criterion 5 of S2 waits for the checkpoint first.
- **Run time.** `tests/test_startup.py` takes about a minute on the home box
  now. S2 and S3 add about 11 cases, each with a poll interval of 1 second.
