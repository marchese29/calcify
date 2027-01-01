# E5.4 Chores own their turns and history: epic plan

Epic: `calcify-dtz.4` (lane Domain). Date: 2027-01-01. First version.

This epic moves the assignee rule from the Create action to the template [5.1,
5.3, 6.3], makes a rotation count from the chore's newest instance, adds "Do one
now" [6.7] (`calcify-ec8`), and gives finished tasks by time and by template
[6.5, 7.3]. Numbers in brackets are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
and the [phase plan](README.md), whose 1.1 to 1.3, 1.5 and 1.8 are the contract.
The files in `docs/decisions/phase-5/` bind it too. It is planned against `main`
at `f2918d2`, which has all of E5.3.

## 1. Stories

Each is stacked on the one before it. All are on the full track, as Dan asked
for this phase.

| Key | Story | Track |
| --- | --- | --- |
| S1 | Read and write a task's one-time mark and its times | full |
| S2 | List finished tasks by time and by template | full |
| S3 | Move the assignee rule from the Create action to the template | full |
| S4 | Count a rotation from the chore's newest instance | full |
| S5 | Do a chore once without carrying it on | full |

**Files.** Anything else a story needs is a finding for triage.

- S1: `src/calcify/model/tasks.py`, `src/calcify/codec/reading.py` and
  `writing.py`; `tests/codec/`, `tests/store/test_write.py`,
  `tests/state/test_write_caldav.py`, and any test that compares the whole text
  of a created object.
- S2: `src/calcify/model/tasks.py`, `src/calcify/api/history.py`, `tasks.py` and
  `wire.py`; `tests/test_model.py`, `tests/test_api_history.py`,
  `tests/test_api_history_caldav.py`, `tests/test_api_wire.py`; `README.md`.
- S3: `src/calcify/model/templates.py` and `instances.py`; in
  `src/calcify/api/`, `schemas.py`, `template_bodies.py` and `wire.py`; in
  `src/calcify/db/`, `schema.py` and `template_encoding.py`; every test and
  helper that builds a `Template` or a `CreateAction`, or sends one;
  `phase_tests/test_phase_3.py` and `test_phase_4.py`.
- S4: a new `src/calcify/model/turns.py`, `src/calcify/model/assignment.py` and
  `instances.py`, `src/calcify/reactor/actions.py`, `src/calcify/api/skip.py` and
  `templates.py`; a new `tests/test_turns.py`, `tests/test_assignment.py`,
  `tests/test_instances.py`, `tests/reactor/test_actions.py`,
  `tests/test_api_skip.py`, `tests/test_api_instances.py`,
  `tests/test_api_instances_caldav.py`; `README.md`.
- S5: `src/calcify/model/instances.py` and `schedules.py`,
  `src/calcify/reactor/happened.py`, `src/calcify/api/schemas.py` and
  `templates.py`; `tests/test_instances.py`, `tests/test_schedules.py`,
  `tests/reactor/test_happened.py`, `test_reactor.py`, `test_actions.py`,
  `test_template_edits.py` and `test_uncomplete.py`,
  `tests/test_api_schemas.py`, `tests/test_api_instances.py`,
  `tests/test_api_instances_caldav.py`, `tests/test_api_skip.py`,
  `tests/test_chores.py`; the marker of `test_chore_turns_and_history` in
  `phase_tests/test_phase_5.py`; `README.md`.

Not `calcify.state`, `calcify.store`, `reactor/reactor.py`, `reactor/steps.py`
or `app.py`. The codec, `api` and `db` are the exceptions the phase plan agrees
(section 3). The edits in `reactor` are this lane's own.

E5.2 may still be open beside this epic. It edits `api/schemas.py`,
`api/wire.py` and `README.md` in other places. Whoever merges second keeps both
changes.

## 2. How it is built

### 2.1 The codec (S1)

`Task.one_time` is there. `Task` gains `created` and `modified`, both
`datetime | None = None`.

| Field | Read from | Written |
| --- | --- | --- |
| `one_time` | `X-CALCIFY-ONE-TIME`, as written. Exactly `yes` is true, anything else false | Like the state. `yes` when true, no line when false. An unknown value stays until the field changes |
| `created` | The first `CREATED` | By `create` only, from its `now`, in UTC. `update` never touches it |
| `modified` | The first `LAST-MODIFIED`, or `DTSTAMP` if that can't be read | Not from the field. `update` stamps both as it does now, and `create` writes `DTSTAMP` as now |

- **The two times are only read.** What a caller puts in them is ignored by
  `create` and `update`, as `etag` is. Both take the time from their own `now`.
- **They are left out of `==`** (`field(compare=False)`). A write changes
  `modified`, so otherwise no written task would equal the one that was asked
  for. Nothing is missed: the ETag is compared and changes with them.
- **A time that can't be read is `None`** and never hides the task, unlike a bad
  `COMPLETED`. The three names join `_AS_WRITTEN` for `VTODO`, so `icalendar`
  does not parse them first. A time without a zone is read in the household's,
  and a day as its midnight, as for `COMPLETED`.

### 2.2 Finished tasks (S2)

`Task.finished_at` is a property in the model: `None` for an open task, else
`completed` for a completed task that has it, else `modified`. So for a cancelled
task it is `modified`, also if another client left a `COMPLETED` on it.

`api/history.py` gains a pure function beside `earlier_instances`:

```python
def finished_since(tasks: Iterable[Task], since: datetime, template_id: TemplateId | None) -> list[Task]: ...
```

- It keeps the tasks whose `finished_at` is `since` or later, newest first. Times
  are compared as instants, by taking `UTC_EPOCH` from each, because plain
  comparison in one zone can't tell the two passes of a repeated hour apart.
- Tasks that finished in the same second are ordered by `created`, the later
  first and those without one last, then by UID and list id. So the order never
  depends on the local copy.
- The route reads the local copy once and makes no other call. A `template` that
  names no template is not checked. The id is only compared.

`wire_finished_task` builds on `wire_task`, so a finished task shows no state
here either.

### 2.3 The rule on the template (S3)

`Template.assignee: AssigneeRule` is required, like the other fields, and
`CreateAction.assignee` goes. `TemplateCreate` and `TemplatePatch` gain
`assignee`, and the API's `CreateAction` loses it, so an action that names one is
422. In the patch, `null` is refused as it is for `schedule`. The members it
names are checked when it is named, and only then, so a rule that holds a member
who has left survives an edit of the title.

**S3 changes only where the rule is.** The Create and the skip give it the same
"previous assignee" as today, that of the instance completed or skipped, and
Start still gives nobody. S4 changes both. Keeping the two apart lets a reviewer
judge the migration on its own.

**The migration** is one new step at the end of `MIGRATIONS`, in SQL, as the
others are. It has two statements, and the order matters:

1. Each template gets `assignee`: that of its own first action that creates
   itself. Else that of the first other template, by id, that has an action
   creating it, and there the first such action in order. Else
   `{"kind": "nobody"}`.
2. Every create action loses `assignee`. The actions keep their order, because a
   follow-up's UID is derived from the action's position [5.6]. An update
   action's `changes.assignee` is another thing and stays.

The first statement takes nothing away, so it does not matter in which order
SQLite visits the rows. This shape was tried on the SQLite in `.venv` (3.55.0):

```sql
UPDATE templates SET definition = json_set(definition, '$.assignee', json(coalesce((
    SELECT json_extract(action.value, '$.assignee')
    FROM templates AS owner, json_each(owner.definition, '$.on_completed') AS action
    WHERE json_extract(action.value, '$.kind') = 'create'
        AND json_extract(action.value, '$.template_id') = templates.id
    ORDER BY owner.id != templates.id, owner.id, action.key
    LIMIT 1
), '{"kind":"nobody"}')));
UPDATE templates SET definition = json_set(definition, '$.on_completed', json((
    SELECT json_group_array(json(json_remove(action.value, '$.assignee')) ORDER BY action.key)
    FROM json_each(templates.definition, '$.on_completed') AS action
)));
```

### 2.4 Whose turn (S4)

A new module, `calcify.model.turns`, holds the rule for the newest instance:

```python
def newest_instance(tasks: Collection[Task], template_id: TemplateId, *, just_finished: Task | None) -> Task | None: ...
```

`tasks` is the whole local copy. It works in this order:

1. The instances of the template, open or finished, without the one-time ones.
   None of them gives `None`.
2. Those with the latest `created`, compared as instants. One without it is older
   than any that has it. If none has it, all of them tie.
3. Of those that tie, one that another of them follows is left out. Following
   goes along `prev_uid` through **any** held task, so an instance that another
   chore made in between, and a one-time one, do not break the chain. A
   `prev_uid` means every held task with that UID, in any list, as the first one
   would depend on the order of the copy. Each walk remembers what it has seen,
   so a loop ends. An instance that only reaches itself is not left out. If a
   loop leaves none, all that tie are kept.
4. If `just_finished` is among the rest, by list and UID, it is that one.
5. Else the one with the greatest UID, then list id.

Every new instance takes its assignee from its own template's rule and that
instance's assignee **as the copy now holds it**, so reassigning it by hand
changes who is next [6.3]. `next_assignee` itself does not change.

| Who makes it | `just_finished` |
| --- | --- |
| A Create action | The completed instance. For an action that creates another template it is no instance of that one, so it never counts there |
| A skip | The skipped task |
| Start | None |

- `instance_after` and `next_after_skip` take the held tasks as an argument.
- The held tasks are read after the last `await` before the instance is built.
  The reactor reads them again on each try, like everything else there.
- Start uses the rule if the body names no assignee, or `null`. One that is named
  wins and is checked as now, whoever's turn it is.
- Two actions of one completion that create the same template take two turns,
  because the second sees the first one's instance.

**No derived UID changes.** They are made from the finished task, the action's
position and the completion time, and none of those is touched.

### 2.5 Do one now (S5)

`InstanceCreate` gains `one_time`, false by default. `null` means false, because
in this body `null` always means the same as leaving the field out (phase plan,
1.3).

- **Making it.** Its assignee comes from the rule as for Start, or from the body.
  It has no `prev_uid`. Without a `due` in the body it is due today, at the
  schedule's `time` if that has one, also when the pattern has no point left. A
  chore with no schedule gives no due date, as Start does until E5.5.
- **Completing it.** `what_happened` and `completed_since` leave one-time tasks
  out, so no trigger runs, whether the completion is seen as it happens, in a
  task that is new to the copy, or on start. Reopening one is left out too. The
  mark is the one the task has after the change, as for its template.
- **Skipping it.** `next_after_skip` gives `None`, so `skip` only cancels it and
  `next` is `null`. Unskip then finds no next instance and only reopens it.
- **Turns.** S4 already leaves it out of the count.

An Update action and a template edit reach an open one-time instance as they
reach any other. It is an open instance of the template [5.3, 6.6].

## 3. The stories

### S1. Read and write a task's one-time mark and its times

**Reading**

1. `X-CALCIFY-ONE-TIME:yes` reads as one-time. No property, an empty value, `no`
   and `YES` do not.
2. `CREATED` and `LAST-MODIFIED` in UTC, with a `TZID`, and without a zone give
   the right instants, the last in the household's timezone. Without them both
   fields are `None`, apart from what 3 says.
3. `modified` is `LAST-MODIFIED` when both it and `DTSTAMP` are there, and
   `DTSTAMP` when `LAST-MODIFIED` is missing, empty or junk. It is `None` if
   neither can be read.
4. An object whose `CREATED`, `LAST-MODIFIED` and `DTSTAMP` are all junk still
   reads as its task, and an edit of its title works and keeps the `CREATED` line
   as it was. The existing cases of malformed values still pass.

**Writing.** Criteria compare the whole text. Only the lines named, and the stamps
every edit writes, differ.

5. `create` writes `CREATED` with the time of `now` in UTC, and no second
   `DTSTAMP`. The result reads back with `created` and `modified` at that time,
   down to the second. What the task given to it holds in those two fields is not
   used.
6. `update` keeps the `CREATED` line as written, also one with a `TZID`, and adds
   none to an object that has none. A task that differs from the object only in
   `created` and `modified` is not rewritten.
7. `create` with the mark writes `X-CALCIFY-ONE-TIME:yes`, and without it no such
   line. Setting it on an object adds the line, and clearing it removes the line.
   The value `no` survives an edit of the title and is replaced when the mark is
   set.
8. Completing, reopening, cancelling and renaming a one-time task leave the line
   as it is.
9. Two tasks that differ only in `created` or `modified` are equal.
10. On the CalDAV test server, through the local copy: a one-time task is created
    and then completed. The task returned each time, and the one a fresh load
    gives, have the mark and the same `created`, and after the completion a
    `modified` that is not before it. The server holds
    `X-CALCIFY-ONE-TIME:yes`.

### S2. List finished tasks by time and by template

1. `finished_at`: `None` for an open task, also one with a `COMPLETED`. The
   completion time for a completed one. `modified` for a completed one without a
   time, and for a cancelled one with and without a `COMPLETED`. `None` for a
   finished task with no usable time.
2. `GET /api/tasks/finished?since=` gives the completed and the cancelled tasks
   of every list, one-off and one-time tasks included, each exactly a `Task` as
   the stream would show it, with `finished_at`. Open tasks are not in it, nor is
   a finished task with no usable time.
3. A task that finished at exactly `since` is in it, and one a second earlier is
   not. `since` with another offset means the same instant.
4. The answer is newest first. Tasks of the same second come in the order of 2.2,
   whatever order the copy holds them in. Two that finished at the same clock time
   in the two passes of the hour repeated in autumn come in the right order.
5. With `template` only the tasks that carry that id are in it. That holds for a
   template that was deleted. An id that nothing carries gives an empty list, 200.
6. A finished task that holds a state and a reason has both `null`.
7. 422 without `since`, and with one that has no offset or is no time. 401
   without a session.
8. The call makes no request to the store and no event, and works while the store
   can't be reached.
9. On the CalDAV test server: a one-off task is completed and another skipped
   through the API. Both are given, and `finished_at` of the skipped one is its
   `LAST-MODIFIED` on the server.
10. The README's Status paragraph names the call.

### S3. Move the assignee rule from the Create action to the template

**The API**

1. `POST /api/templates` with each of the three rules stores it, and the answer,
   the snapshot and `template.upserted` have it. Left out, it is
   `{"kind": "nobody"}`.
2. `PATCH` with a rule replaces it, and without one keeps it. `null` is 422. A
   rule that names an unknown or a removed member is 422 in both calls, for a
   fixed member and for any place in a rotation. An empty rotation and one with a
   member twice are 422.
3. A template whose stored rule names a member who was removed can be renamed.
4. A create action with an `assignee` is 422 in both calls, whatever its value.
   The actions in an answer have no such key. An update action's
   `changes.assignee` works as before.
5. `due_rule` and `change_open_instances` are still 422.
6. An edit of the rule alone writes no instance, also when the template lets edits
   reach open ones. E5.6 changes that.

**What the rule gives**

7. An instance made by a Create, of its own template and of another one, and by a
   skip, takes the rule of the template it is made from. The existing tests of who
   gets an instance keep their expected answers.
8. Starting a template with a fixed rule still gives nobody. S4 changes this test.

**The migration.** Each test opens a database that has the steps before this one,
with rows in the JSON that release wrote, given as literals.

9. A template that creates itself twice, after an update action, gets the first of
   the two rules, also when a template with a smaller id creates it with another
   rule.
10. One that does not create itself gets the rule of the template with the
    smallest id that creates it, and there that of the first such action. The rows
    were inserted in another order than by id.
11. One that nothing creates gets nobody, also when it has an update action.
12. Each of the three kinds of rule is carried over whole, a rotation in its
    order.
13. Every other field is as it was: text with quotes, accents and an emoji, `null`
    and a boolean. A template with twelve actions keeps their order. No action has
    an `assignee`, except in an update's `changes`, also where it is `null`.
14. The database opens with no templates, and a second opening changes nothing. The
    stored shape of a new template equals that of a migrated one.

**Earlier tests**

15. Phase tests 3 and 4 name the rules on the templates and change in nothing
    else. Both pass. `test_chore_turns_and_history` with `--runxfail` gets past
    the making of its chore.
16. The derived UIDs that the reactor and skip tests fix do not change.

### S4. Count a rotation from the chore's newest instance

**The newest instance**, as a pure function. Each tie is tested in every order of
the tasks, or for more than four in the given and the reverse order.

1. The one with the latest `created`, whether open, completed or skipped, in any
   list, and whoever it follows. An instance of another template, a one-off task
   and a one-time instance never count. With none left it is `None`.
2. One with a `created` is newer than one without. Two in the two passes of the
   repeated hour, in the household's timezone, are told apart.
3. The cases the phase plan names (section 3), each with all instances at the same
   `created`, and again with none:
   - T1 was completed and made T2. With T2 just finished it is T2.
   - T1 was completed, and T3 was started by hand. With T3 just finished it is T3,
     and with T1 just finished it is T1.
   - A loop of two, a task that follows itself, and a loop beside an instance
     outside it. Each ends. The last gives the one outside.
4. T1, T2 and T3 in a chain give T3, also when T1 is said to be just finished.
   They do as well when what links T1 and T3 is a task of another template, or a
   one-time one.
5. With T1 and T3 not linked and nothing just finished, it is the one with the
   greater UID. With one UID in two lists it is the one in the greater list id.
6. A `prev_uid` that names no held task is no link.

**Who gets an instance**

7. In a rotation of A, B and C, completing the newest instance, held by A, gives
   the next to B. So does skipping it, and a Create of this template by another
   chore's action, whoever held the instance that was completed there.
8. The newest instance is reassigned from A to B, and the next goes to C. An older
   instance is completed while a newer one, held by B, is open: the next goes to
   C.
9. Start with an empty body, and with `"assignee": null`, gives the rule's
   member: the fixed one, the next of a rotation, or nobody. A chore with no
   instance starts at the first member. A member who was removed is skipped in a
   rotation and is nobody as a fixed one.
10. Start with an assignee uses that one, and the turn after it counts from it. An
    unknown one is 422 and nothing is written. The refusals come in the order they
    had.
11. The newest instance held by A is deleted. The next Start counts from the one
    before it.
12. An instance is completed and made the next, for B. Un-completing deletes that
    one, and completing again gives it to B again. The same with skip and unskip.
13. A create that the store failed is tried again after the newest instance was
    reassigned. The instance goes to the member after the new assignee.
14. One completion with two creates of the same rotating template gives two
    members, in order.
15. On the CalDAV test server: a chore with a rotation of two is started,
    completed, started again by hand once the follow-up is there, and skipped,
    all through the API. The four instances go to A, B, A and B, also when they
    are made within one second. Each has a `CREATED` on the server.
16. Phase tests 3 and 4 pass with no change.
17. The README says that a chore's instances take turns by its rule, however they
    are made.

### S5. Do a chore once without carrying it on

**Making one**

1. `{"one_time": true}` is 201. The instance has the mark, the template's fields
   and no `prev_uid`, and the server holds `X-CALCIFY-ONE-TIME:yes`. Both the
   stream and the snapshot have `one_time` true.
2. `false`, `null` and no field make an ordinary instance.
3. Its due date, on a Friday: today for a weekly pattern on Tuesdays, for one that
   starts in the future and for one whose last point has passed. Today at 19:30
   for a schedule with that `time`. Today for an after-completion schedule. None
   without a schedule. A `due`, a list and an assignee in the body are used.
4. A rotation gives it the next member, and does not count it afterwards: two in a
   row go to the same member, and so does the Start after them.

**Finishing one.** The template creates itself and another template, and updates a
third.

5. Completing it runs none of the three actions. That holds when it is completed
   through the API, by another client, when the copy first sees it completed, and
   when it was completed while calcify was stopped. An ordinary instance completed
   after it still runs all three.
6. Un-completing it writes and deletes nothing else.
7. Skipping it is 200 with `next` `null`, with one write. Unskip reopens it with
   one write. Skipping it again gives the same.
8. With an ordinary instance of the same chore open, completing and skipping a
   one-time one leaves that instance as it is and adds none.
9. An Update of another chore's completion, and a template edit that reaches open
   instances, still change an open one-time instance.

**The whole**

10. In `tests/test_chores.py`, against the CalDAV test server: an instance of a
    stopped chore is made with `one_time` and completed with a direct CalDAV
    write. An ordinary instance of another chore is then completed, and its
    follow-up arrives. The server holds no instance that follows the first. No
    test sleeps to show that nothing happened.
11. The `xfail` marker of `test_chore_turns_and_history` is removed, and the test
    passes on Radicale and on Stalwart. Its steps do not change, and no other
    marker does.
12. The README says that a chore can be done once without starting it again.
13. The commit that ends the story fixes `calcify-ec8`, and its pull request says
    so.

No test in this epic sleeps or relies on how long something takes. Instances that
a test needs in a known order are put in the store with a `created` of their own,
because the in-memory store writes none.

## 4. Choices made here

- **The rule moves before the count changes.** S3 is a large but mechanical
  change with a migration that can't be taken back. S4 is small and is all
  judgement. Between the two, main does what it does today.
- **The migration is SQL.** A step is a tuple of statements today, and a step that
  runs Python would tie it to code that later epics change. A merged step never
  changes.
- **A row that isn't JSON stops the start.** Only calcify writes the rows, and the
  step is undone as a whole, so nothing is lost. Today such a row fails every read
  of the templates.
- **`DTSTAMP` stands in for `LAST-MODIFIED` in the codec,** not in
  `finished_at`. The contract puts it in the meaning of the time, and no other
  code needs to know which of the two it was.
- **A chain is followed through any task,** because the phase plan says "directly
  or through other instances" and does not say of which chore.
- **Accepted limit: two instances made at the same moment can go to the same
  member.** For example, two members press Start at once, or one skips while the
  reactor makes an instance. Each counts from what the copy then holds. A lock
  over the API and the reactor would cost more than handing one of them over.
- **Accepted limit: a long chain without `CREATED` is walked once for each
  instance that ties.** That happens for the first instance made after the
  upgrade. From then on one instance is newer than the rest.

## 5. Handed on

- **E5.5** finds the template's rule beside its due rule, and instances made in
  three places: a Create, a skip and the instances route. A one-time instance is
  due on the day it is made: E5.5 applies the due rule to that day, which also
  gives a chore without a schedule its due date. It never sets a first date.
- **E5.6** decides what an edit does to a one-time instance. Until then an edit of
  the schedule gives it the schedule's next point, as it does any open instance.
  It also carries the assignee rule to open instances, and has `finished_at` and
  `created` in the model for the dates it works out.
