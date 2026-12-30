# Phase 3: Chores

Phase epic: `calcify-skx`. Date: 2026-12-30. Second version: section 5 says how
the findings on the first were handled.

This plan covers the phase only. It fixes the contract the lanes share, the
phase test, and the order of the epics. Each epic gets its own plan in this
folder when it starts. It ranks below the
[design](../../design/2026-11-21-caldav-storage.md); numbers in brackets are
design sections. The breakdown is
[here](../../design/2026-12-29-implementation-breakdown.md).

What phase 3 adds: members define templates; completing an instance in any
client runs its template's actions; un-completing takes the untouched
follow-ups back; editing a template reaches its open instances; a template can
be started. Postpone, skip and history stay stubs until phase 4.

## 1. Contract

The Domain lane owns the contract, epic E3.1 (`calcify-skx.1`), as one
light-track story (1.8). Only the Domain lane changes `calcify.model`.

### 1.1 Model types

All are frozen dataclasses with slots. Templates go in a new
`calcify.model.templates`.

| Type | Fields or meaning |
| --- | --- |
| `CalendarSchedule` | `pattern: str`, `starts: date`, `time: time \| None = None` |
| `AfterCompletionSchedule` | `interval: CalendarDuration`, `time: time \| None = None` |
| `NoSchedule` | No fields |
| `Schedule` | `CalendarSchedule \| AfterCompletionSchedule \| NoSchedule` |
| `InvalidSchedule` | Exception (a `ValueError`): the schedule can't give due dates. Raised when a schedule is constructed. E3.3 writes the checks |
| `ScheduleDue`, `OffsetDue` | When a new instance is due: the created template's schedule, or `offset: CalendarDuration` after the completion |
| `DueRule` | `ScheduleDue \| OffsetDue` |
| `FixedAssignee`, `RotationAssignee`, `NoAssignee` | `member: MemberId`; `members: tuple[MemberId, ...]`; no fields |
| `AssigneeRule` | `FixedAssignee \| RotationAssignee \| NoAssignee` |
| `CreateAction` | `template_id: TemplateId`, `due: DueRule`, `list_id: ListId \| None`, `assignee: AssigneeRule`. A `list_id` of `None` means the created template's list |
| `UpdateAction` | `template_id: TemplateId`, `changes: InstanceChanges` |
| `Action` | `CreateAction \| UpdateAction` |
| `InstanceChanges` | `summary`, `description`, `priority`, `categories`, `alarm`, `assignee`, each its `Task` type or `KEEP` (the default), a one-member enum meaning "leave as it is" |
| `Template` | `id`, `summary`, `description`, `priority`, `categories`, `alarm`, `list_id`, `schedule`, `on_completed: tuple[Action, ...]`, `apply_edits_to_open_instances: bool` |

`Task` does not change. It already holds `template_id`, `prev_uid` and
`assignee`, and the codec reads and writes all three [4.2].

Added to `calcify.model.changes`:

| Type | Fields or meaning |
| --- | --- |
| `TemplateAdded`, `TemplateUpdated`, `TemplateDeleted` | `template`; `before` and `after`; `template` as last seen |
| `TemplateChange` | The three above |
| `SyncFinished` | `began: datetime`, `complete: bool`: a sync pass has ended. `complete` means the lists were looked up and every one of them was synced. It follows every change of that pass |
| `Change` | Becomes `TaskChange \| ListChange \| SyncFinished` |

### 1.2 Seams between lanes

Added to `calcify.model.ports`. `TaskWriter`, `TaskFeed` and `Subscription`
stay as they are, and the reactor uses them.

```python
class TaskReader(Protocol):
    """Implemented by calcify.state. Used by the reactor."""

    def tasks(self) -> tuple[Task, ...]: ...


@dataclass(frozen=True, slots=True)
class TemplateSubscription:
    """``templates`` and ``changes`` are taken at one moment."""

    templates: tuple[Template, ...]
    changes: AsyncIterator[TemplateChange]


class TemplateFeed(Protocol):
    """Implemented by calcify.api. Used by its event stream and by the reactor."""

    def subscribe(self) -> AbstractAsyncContextManager[TemplateSubscription]: ...


class Definitions(Protocol):
    """What the reactor reads from calcify's database. Implemented by calcify.db."""

    async def template(self, template_id: TemplateId) -> Template | None: ...
    async def members(self) -> tuple[Member, ...]: ...


class Checkpoint(Protocol):
    """How far the reactor has got. Implemented by calcify.db."""

    async def load(self) -> datetime | None: ...
    async def save(self, at: datetime) -> None: ...
```

- `TaskReader.tasks` gives every held task, finished ones included. It does
  not wait, so a caller that subscribes and then calls it, with no `await`
  between, has the tasks and the changes of one moment.
- The api never calls the reactor and the reactor never imports the api [8].
  A template edit reaches the reactor as a `TemplateUpdated`, given to it by
  `calcify.app`.
- `Definitions.template` reads the database when a trigger starts, so a change
  to a template's actions counts from the next completion [6.6].

### 1.3 Due dates and new instances (E3.3)

Pure functions in `calcify.model`. "Day" is a day in the household's timezone,
from the config.

```python
def next_due(
    schedule: Schedule, *, completed: datetime, previous_due: DueDate | None, timezone: ZoneInfo
) -> DueDate | None: ...
def first_due(schedule: Schedule, *, today: date, timezone: ZoneInfo) -> DueDate | None: ...
def offset_due(offset: CalendarDuration, *, completed: datetime, timezone: ZoneInfo) -> DueDate: ...
def new_instance(
    template: Template,
    *,
    uid: TaskUid,
    list_id: ListId,
    due: DueDate | None,
    assignee: MemberId | None,
    prev_uid: TaskUid | None,
) -> Task: ...
```

| Schedule | `next_due` | `first_due` |
| --- | --- | --- |
| Calendar | The first point of the pattern on a day after both the day of completion and the day of `previous_due` | The first point on or after `today` |
| After completion | `offset_due` of the interval, at `time` if there is one | `today`, at `time` if there is one |
| None | `None` | `None` |

- `previous_due` is the due date of the completed instance when it is an
  instance of the template being created, and `None` otherwise. So "bins every
  Tuesday", done on Monday, is next due a week on Tuesday, not tomorrow.
- **Pattern.** The value of an RRULE, such as `FREQ=WEEKLY;BYDAY=TU`. `starts`
  is the first day it may fall on, and anchors `INTERVAL` and anything the rule
  leaves out. `FREQ` is daily, weekly, monthly or yearly. `COUNT`, `UNTIL`,
  `BYHOUR`, `BYMINUTE` and `BYSECOND` are refused, and so is a pattern with no
  points. `python-dateutil`, already locked through `icalendar`, computes it.
- **Day or time.** Whole days give a day. An interval or offset with hours,
  minutes or seconds gives a time in the household's timezone. A schedule with
  a `time` gives that time of day on the day. An interval must be more than
  zero, and one that isn't whole days takes no `time`. Both are
  `InvalidSchedule`.
- `new_instance` copies the title, notes, priority, tags and alarm. With no due
  date it leaves the alarm out, because an alarm is relative to the due date
  and the codec refuses one without the other.

### 1.4 What the reactor does (E3.4 to E3.7)

**What happened to a task (E3.4).** Only instances whose template exists do
anything. "Completed" means the status is `COMPLETED`.

| Change | Means | Does |
| --- | --- | --- |
| Not completed, then completed | Completed | Runs the template's actions in order [5.2] |
| Completed, then open | Reopened | Runs the un-completing rule |
| New to the copy, and already completed | Unknown | Runs the actions if it was completed at or after the checkpoint (below) |
| Anything else: created, edited, cancelled, deleted | Bookkeeping | Nothing [6.7] |

A completed instance that is changed and stays completed fires nothing, even if
its completion time changes.

**Create (E3.5).**

- The new UID is a UUIDv5, in a namespace fixed in the code, of the completed
  instance's UID, the action's position in `on_completed`, and the completion
  time in UTC [5.6]. A test pins one UID as a literal.
- An action whose UID is already held in any list is done. So is one whose
  `create` raises `Conflict`.
- `prev_uid` is the completed instance's UID, whichever template is created.
- **Assignee.** Members who are no longer current are skipped. A rotation gives
  the member after the completed instance's assignee, wrapping round, or the
  first one if that assignee is nobody or not in the rotation [6.3]. A fixed
  assignee who is gone, or a rotation with nobody left, gives nobody.
- A completed task without a completion time counts as completed when the
  reactor sees it, and its UID is derived without a time.

**Update (E3.5).** Changes every instance of the template that is open when the
action runs, with `if_match=None`. An alarm is left out for an instance with no
due date. Un-completing does not undo an Update.

**Un-completing (E3.6).** The reactor keeps in memory the ETag of each instance
it wrote. When an instance is reopened, it deletes the open instances whose
`prev_uid` names it and that are still at that ETag, sending the ETag [6.7].
Everything else stays, and so does a follow-up whose delete is refused. After a
restart the reactor holds no ETags, so follow-ups made before it are all kept
[6.7].

**Template edits (E3.7).** On a `TemplateUpdated`, if `after` has
`apply_edits_to_open_instances` on:

- If any of the title, notes, priority, tags or alarm changed, all five are
  written to every open instance [6.6].
- If the schedule changed, each open instance's due date is worked out again:
  by `next_due` from its predecessor if the copy holds it and it is completed,
  otherwise by `first_due` with today. The alarm is then set again too: the
  template's if the instance has a due date, none if it doesn't. So an instance
  that gains a due date also gains the template's alarm.
- A change to only the list, the actions or the setting writes nothing.
- The list and the assignee of an instance never change this way.

When calcify itself changes an instance it wrote that nobody has touched, by an
Update or a template edit, it stays untouched and the kept ETag moves on.

### 1.5 Failures, restarts and the checkpoint (E3.4)

**One failure rule.** A trigger, an un-completing and a template edit are each
a series of steps, and a step is one task write. E3.4 builds this rule once,
and E3.5, E3.6 and E3.7 use it.

- A step that can't work is logged and dropped. That covers a template or list
  that is gone and a task that can't be written (`UnwritableTask`).
- A step that fails with a `StoreError`, or a change that `State` gives up on
  with a `Conflict`, waits. The steps after it still run, and so does the work
  for every other task.
- Waiting steps are tried again at each `SyncFinished`, in their order. A step
  that succeeded is never run again, so a retry can't redo an Update or bring
  back a follow-up that someone has since deleted.
- Before a retry, a trigger's step is dropped if its instance is no longer
  completed with the same completion time. A trigger keeps the actions it
  started with. A template edit's step uses the template as it now is.
- **Giving up.** A step that has failed 10 times at a `SyncFinished` with
  `complete` on is logged as an error and dropped. Such a pass shows that the
  server is up, so an outage never uses up the tries, and a refusal that will
  not change, such as a read-only list, ends after 10 polls. That one write is
  then lost, and a person can start the chore by hand.

**The checkpoint [5.6].**

- At a `SyncFinished` with `complete` on, once every change before it is
  handled and no trigger's step is waiting, the reactor saves `began`, in whole
  seconds rounded down. It may skip the save if no task has changed since the
  last one.
- On start, the actions of every instance completed at or after the checkpoint
  are run, and no others. Derived UIDs make that harmless for the ones already
  done.
- With no checkpoint, which is the first start, nothing is run and the current
  time is saved.
- A completed task without a completion time is not run on start.
- When the reactor's subscription is ended for falling behind, it subscribes
  again and does the same as on start.
- A waiting un-completing or template edit does not hold the checkpoint back.
  It is in memory only, so a restart loses it.

### 1.6 Routes

Every route needs a session, and any member may call it.

| Route | Request | Success | Refusals |
| --- | --- | --- | --- |
| `POST /templates` | `TemplateCreate` | 201, `Template` | 422 |
| `PATCH /templates/{id}` | `TemplatePatch` | 200, `Template` | 404. 422 |
| `DELETE /templates/{id}` | | 204 | 404 |
| `POST /templates/{id}/instances` | `InstanceCreate` | 201, `WriteResult` | 404 unknown template. 422 unknown list or assignee, or values that can't be written. 502 |

- **Order of refusals.** 401, then 422 for a wrong shape, then 404, then 422
  for a schedule that is refused or an id that names nothing.
- Ids that must exist, or 422: `list_id` on the template and on a Create, the
  `template_id` of an action, and every member in an assignee rule or an
  Update. A `PATCH` checks only the fields it names.
- A template's id is a random UUID, made by calcify.
- In a request, an action's `template_id` may be left out or `null`, which
  means the template that owns the action. Otherwise a chore that repeats could
  not be created in one call. A response always has the real id.
- Templates have no ETag. The last `PATCH` wins, field by field.
- Deleting a template that other templates' actions name is allowed. Those
  actions then do nothing (1.5). Its instances stay as one-off tasks [3.1].
- An instance made by `POST .../instances` has a random UUID and no
  predecessor. What the body leaves out, or gives as `null`, is the template's
  list, `first_due` with today, and nobody as assignee.

**Wire shapes**, in `api/schemas.py`. What changes from the stubs:

- `CalendarSchedule` gains `starts` (required) and `time`.
  `AfterCompletionSchedule` gains `time`. A `time` is `HH:MM` or `HH:MM:SS`,
  without an offset or a fraction.
- `CreateAction.template_id` and `UpdateAction.template_id` may be `null` in a
  request.
- `UpdateAction.changes` is a new `InstanceChanges`: the fields in 1.1, with
  only the ones present changed. It replaces `TaskPatch`, because a fixed due
  or start date makes no sense in an action that runs many times.
- **`KEEP` is written by leaving the field out**, in every response and event.
  So an Update that changes only the assignee reads back with only `assignee`
  in `changes`, and `null` always means "clear". A client can send back what it
  read. Today's encoder writes defaults, so the shape needs its own rule.
- `OffsetDue.offset` can't be negative, and `RotationAssignee.members` can't
  name a member twice, as the member after them would not be clear. Both are
  422 from the shape.
- `summary` in `TemplateCreate`, `TemplatePatch` and `InstanceChanges` is
  `Summary`, so a blank title is 422. This settles `calcify-ilu`.
- In `TemplatePatch` and `InstanceChanges`, `null` clears `description`,
  `alarm` and `assignee`, makes `priority` 0 and `categories` empty, and is 422
  for every other field.
- Template bodies refuse what the codec could never write: control characters
  in text, an empty tag, and an alarm after the due date. A member finds out
  when saving the template, not when a chore silently fails to come back.

### 1.7 Events

| Event | Data | Sent when |
| --- | --- | --- |
| `template.upserted` | The wire `Template` | `TemplateAdded` or `TemplateUpdated` |
| `template.removed` | The wire `Template`, as it was | `TemplateDeleted` |

- `snapshot.templates` holds every template. No template change is missed or
  repeated between the snapshot and the events after it.
- No order is promised between template events and task events.
- `SyncFinished` sends nothing.
- "Not running" [6.7] needs no field. A client sees it when no task in the
  stream carries the template's id.

### 1.8 The contract story

One light-track story under `calcify-skx.1`, with types and shapes and no
behavior beyond validating and encoding bodies:

- The types in 1.1 and the protocols in 1.2, with no implementation.
- The wire shapes in 1.6 and the two events in 1.7. The handlers stay stubs,
  and `tests/test_api_stubs.py` follows the new shapes.
- `api/wire.change_event` returns `None` for a `SyncFinished`.

The functions in 1.3 and the checks behind `InvalidSchedule` are E3.3's. The
story touches `src/calcify/model/`, `src/calcify/api/schemas.py`,
`src/calcify/api/wire.py` and `tests/`.

## 2. Phase test

`phase_tests/test_phase_3.py`, in the `phase_tests` suite. Run it with:

```bash
uv run pytest phase_tests/test_phase_3.py --runxfail
```

It starts the CalDAV test server, the identity provider and calcify, and drives
calcify only over HTTP. It never imports `calcify`. Direct CalDAV requests
stand in for another client. The rules of the earlier phase tests hold: an
`AssertionError` only for what calcify did, and nothing that only Radicale
does.

**Set-up.** Two task lists, `home` and `kitchen`. Two people, A (`dana`, the
admin) and B (`sam`). The household's timezone is `America/Los_Angeles`, and
calcify polls every 15 seconds.

**Timing.** What calcify does after an API call arrives within 5 seconds of the
response. What follows a direct write arrives within 20, one poll and the time
to sync. Step 7 completes three times in a row, so a calcify that waits for a
poll fails it.

"Both" means both event streams. A direct completion rewrites the object with
`STATUS:COMPLETED` and the current time as `COMPLETED`. Where a step needs the
day of completion, it reads `COMPLETED` from the server.

1. **Sign in.** A and B sign in and open `/events`. The snapshot has no
   templates.
2. **Templates.** A creates "Empty dishwasher" (no schedule, no actions, an
   alarm at the due time) and "Start dishwasher" (no schedule). Start's actions
   create itself, by leaving out `template_id`, and create Empty in `kitchen`,
   due in 4 hours and assigned to A. Each call returns 201 and both get
   `template.upserted`. The self-creating action comes back with Start's own
   id. A blank title and an action that names no existing template are 422.
3. **Start it.** B posts to Start's `/instances`: 201. Both get the instance
   S1, with no due date, assignee or predecessor.
4. **Complete it elsewhere.** S1 is completed by a direct write. Both get
   `task.removed`, then S2 of Start with no due date, then E1 of Empty in
   `kitchen`, due 4 hours after the `COMPLETED` time and assigned to A. Both
   new tasks name S1 as `prev_uid`. On the server they carry
   `X-CALCIFY-PREV`, and E1 has a `VALARM`.
5. **Repeated poll.** A direct write adds a note to the completed S1, so the
   next sync reports it again. A second one adds a one-off task. The next event
   on both is that task, and the server holds one open instance of each
   template.
6. **Un-complete.** B edits E1's notes through calcify. S1 is reopened by a
   direct write. Both get `task.upserted` for S1 and `task.removed`, reason
   `deleted`, for S2. E1 is still on the server.
7. **Rotation.** A creates "Water plants", due 4 days after completion, whose
   action creates itself with the rotation A, B, and starts it assigned to A.
   It is completed through the API three times. The new instances are assigned
   to B, A and B, each due 4 days after the day of completion.
8. **Calendar.** A creates "Bins out" with `FREQ=WEEKLY;BYDAY=TU` starting on
   2035-01-02, a Tuesday, that creates itself, with edits to open instances
   turned off. Started, it is due 2035-01-02. Completed, the next is due
   2035-01-09.
9. **Update.** A creates "Dana is home", whose one action assigns open
   instances of Water plants to A. Its `changes` come back with only
   `assignee`. A starts it and completes it. The open Water plants, assigned to
   B, is now assigned to A.
10. **Template edits.** A renames Bins out, and then renames Water plants and
    sets its interval to 7 days. Both get `template.upserted` for each. The
    open Water plants gets the new title and is due 7 days after its
    predecessor's day of completion. Bins out's open instance keeps its old
    title on the server.
11. **Delete a template.** A deletes Bins out: 204, and both get
    `template.removed`. Its open instance is completed through the API, and
    nothing follows.
12. **Stop a chore.** The open Water plants is deleted by a direct write. Both
    get `task.removed`. A one-off task is then added by a direct write, and it
    is the next event on both. That wait takes another poll, so the checkpoint
    is past every completion so far before the restarts below.
13. **Restart mid-trigger.** S1 is completed again by a direct write. The test
    reads the server until the first new follow-up is there, stops calcify at
    once, and starts it again with the same config and database. Within 20
    seconds the server holds exactly one new instance of Start and one new
    instance of Empty that name S1. E1 from step 4 is still there beside them.
    A new stream's snapshot still has the three remaining chores and "Dana is
    home".
14. **Completed while stopped.** Calcify is stopped, the open Start is
    completed by a direct write, and calcify is started. Both follow-ups
    appear, once.
15. **Reopen through the API.** The instance completed in step 14 is reopened
    with `POST .../reopen` and its ETag from the server. Within 5 seconds both
    its follow-ups are gone.
16. **What the server holds.** Read directly, the two lists hold exactly the
    tasks the steps leave, open and completed. That catches a duplicate, a
    deleted chore that came back in either restart, and a follow-up from step
    11 or 12.

In step 13, "the three remaining chores" are Start, Empty and Water plants. The
step can't choose the moment calcify stops, so it may stop after both writes.
The outcome it checks is the same either way. E3.10 tests the exact moment
between them.

**Failing until the phase is done.** The test is marked
`xfail(strict=True, raises=AssertionError)`. It fails at the first step that
needs something main doesn't have yet: step 2 while the template routes are
stubs, and a later one if E3.2 has merged. Step 10 needs E3.7, which merges
after everything else the test uses, so **E3.7's last story removes the
marker**. That is the same agreed exception to lane ownership as in the earlier
phases.

**The story** (unit `phase-test`, one story, full track) also:

- Moves the helpers of `test_phase_2.py` that phase 3 needs into
  `phase_tests/calcify_client.py`, so there is no second copy. Phase 2's steps
  do not change.
- Adds one case to `tests/test_caldav_premises.py`: a task with the three
  `X-CALCIFY-*` properties and a `VALARM`, completed by a direct write, is read
  back with all of them. Steps 4 to 15 rest on that, and the marker would hide
  a server that drops one.

## 3. Epics, lanes and order

| Unit | Lane | Waits on | Why |
| --- | --- | --- | --- |
| E3.1 Phase contract (`calcify-skx.1`) | Domain | Nothing | Every lane builds on its types, protocols and shapes |
| Phase test (`phase-test`) | Ops | E3.1 | Follows the contract's routes and events. Only E3.7 and E3.10 wait on it |
| E3.2 Templates in the database (`calcify-skx.2`) | Server | E3.1 | Stores and serves the contract's types. Needs nothing from the reactor |
| E3.3 Schedules (`calcify-skx.3`) | Domain | E3.1 | Pure functions over the contract's types |
| E3.4 Reactor (`calcify-skx.4`) | Domain | E3.1, E3.3 | Next in its lane. Tested with fakes of the database and of the actions |
| E3.8 Start a template (`calcify-skx.8`) | Server | E3.1, E3.2, E3.3 | Next in its lane. Reads the stored template and calls `first_due` and `new_instance` |
| E3.5 Actions (`calcify-skx.5`) | Domain | E3.1, E3.2, E3.3, E3.4 | Runs inside the reactor's trigger, needs due dates, and wires the reactor into the app with E3.2's database side |
| E3.6 Built-in rules (`calcify-skx.6`) | Domain | E3.1, E3.4, E3.5 | Deletes what E3.5 creates, by the ETags kept then |
| E3.7 Template edits reach open instances (`calcify-skx.7`) | Storage | E3.1, E3.2, E3.3, E3.4, E3.5, E3.6, E3.8, phase test | Needs template changes, due dates and the failure rule. It edits the same reactor code as E3.6 and must keep E3.6's ETags right. It comes last so that it removes the marker |
| E3.10 Chore scenarios end to end (`calcify-skx.9`) | Ops | E3.1, phase test, E3.7 and all it waits on | Tests the finished behavior |

Run order: the contract; then the phase test, E3.2 and E3.3 together; then E3.4
and E3.8 together; then E3.5, E3.6, E3.7 and E3.10. The Domain chain is the
critical path.

Notes that bind the epic plans:

- **E3.2** owns everything in `calcify.db` for this phase: the templates, and
  the implementations of `Definitions` and `Checkpoint` with their migration.
  `Database` blocks, so those two run it off the event loop. It also fills
  `snapshot.templates` and sends the template events. A template change and its
  telling are one step, as in `Membership`. `calcify.db` does not import
  `calcify.api`. It turns `InvalidSchedule` into a 422.
- **E3.3** adds `python-dateutil` to `pyproject.toml`. Finding that a pattern
  has no points must be quick: `FREQ=DAILY;BYMONTH=2;BYMONTHDAY=30` takes the
  library 5 seconds on the home box.
- **E3.4** implements `State.tasks` and publishes `SyncFinished`, in its first
  story. This is an agreed exception to lane ownership, limited to
  `src/calcify/state/` and its tests. No other unit edits them at that time. It
  builds the failure rule and the checkpoint of 1.5, ends at a reactor that
  calls a stand-in for the actions, and wires nothing into the app.
- **E3.5** wires the reactor into `calcify.app`, also an agreed exception. From
  its last story on, completing an instance works for real.
- **E3.6** has little code beyond un-completing. Deleting, cancelling and "not
  running" are mostly tests that nothing happens.
- **E3.7** is in the Storage lane, but its work is in `calcify.reactor`. No
  Domain unit runs beside it, so nothing collides. It tests that an instance
  which gains a due date gains the template's alarm.
- **E3.8** tests that a refused pattern is 422 on `POST` and `PATCH
  /templates`, because it is the first unit with both E3.2 and E3.3 merged.
- **E3.10** covers what the phase test can't time or leaves out. A bug it finds
  is fixed in the module that has it, in the same story.
  - A stop exactly between the two writes of a trigger.
  - A CalDAV server that is down when a trigger, an un-completing and a
    template edit each run, and then comes back.
  - A follow-up edited in another client before the un-completing: it is kept.
  - Un-completing an instance that was completed before a restart: every
    follow-up is kept, and completing it again leaves two open [6.7].
  - A chore stopped by a delete, which stays stopped after a restart.

## 4. Choices the design leaves open

None changes a sentence of the design. The checkpoint and the kept follow-ups
after a restart are in the design since 2026-12-30 [3.1, 5.6, 6.7].

What the checkpoint does not cover:

- A completion made offline that reaches the server after its time has passed
  the checkpoint is missed if calcify is stopped when it arrives.
- A follow-up deleted before the checkpoint has passed the completion that made
  it comes back if calcify is restarted in that time. Normally that is one
  poll. It is up to 10 polls while a step waits. If a list can't be synced, it
  is until that list can be, because a completion in it may not have been seen.

Others:

- The API takes a calendar pattern as an RRULE and a start day. How a person
  writes one is a question for the web client's own plan.
- The next point of a calendar schedule comes after the previous due day as
  well as the completion, so doing a chore early does not repeat it.
- A started after-completion chore is due today, as nobody knows when it was
  last done.
- An action is identified by its position, so nothing is added to the template.
  If actions are reordered between a trigger and a restart that runs it again,
  a second follow-up can be made.
- An Update has no derived UID. Run again after a restart, it can overwrite a
  change made since the completion.
- A template edit is applied just after the `PATCH` returns. If calcify stops
  before it is through, some open instances keep the old values until the next
  edit.
- A member who was removed is skipped in rotations and fixed assignments, so no
  new chore goes to someone who has left.
- Any member may manage templates. The design keeps only member management for
  the admin [6.9].

## 5. Findings on the first version

| Finding | Handled |
| --- | --- |
| The checkpoint contradicts design 3.1 | Dan agreed to it on 2026-12-30, and the design has it [3.1, 5.6] |
| The un-completing rule is lost at a restart, against design 6.7 | Dan accepted the limit on 2026-12-30, and the design has it [6.7]. E3.10 tests it (section 3) |
| `KEEP` has no wire form, so an Update reads back as clearing fields | A field that is kept is left out of every response and event (1.6). The contract story tests it, and step 9 checks it |
| A retry repeats actions that already succeeded | Only the steps that failed are retried, and the steps after a failed one run in the same pass (1.5) |
| A lasting refusal is retried forever and freezes the checkpoint | A step is dropped after 10 tries with the server up. `SyncFinished` says whether the pass was complete, and section 4 says what is lost (1.5) |
| No failure rule for un-completing or template edits | One rule covers all three. Only a trigger holds the checkpoint back (1.5) |
| An instance that gains a due date never gets the alarm | A schedule change sets the alarm again from the template (1.4). E3.7 tests it |
| The phase-test story's criterion depends on merge order | It fails at the first step that needs what main lacks (section 2) |
| Nobody owns refusing a negative offset | The wire `OffsetDue` refuses it, in the contract story (1.6) |

Also changed: a rotation can't name a member twice, and step 12 waits for one
more poll, so that the restarts can't run an old completion again.
