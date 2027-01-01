# CalDAV as calcify's storage layer

Date: 2026-11-21 (revised 2026-12-31)
Status: draft for review. Nothing here is implemented yet.

## 1. Summary

Calcify is a server and web client that points at a CalDAV account the user
already has. Every task it shows is an ordinary CalDAV task (a `VTODO`), so
existing clients such as Apple Reminders with Siri keep working on the same
data. Calcify adds what those clients lack: chores defined once as
**templates** that react when a task is completed, and assignment to household
members.

Tasks, open and completed, live in CalDAV. Calcify's own database holds the
definitions CalDAV has no equivalent for: templates, members and sign-ins.
Calcify also keeps an in-memory copy of the tasks for querying, rebuilt from
the server on start.

## 2. Tenets

1. **Compatibility is best effort.** If a feature has no native CalDAV
   representation, it works only in calcify's own client. We do not bend the
   design to surface it elsewhere.
2. **We never break other clients.** Everything calcify writes is a valid
   `VTODO` that a client with no knowledge of calcify can display and edit.
3. **Native fields wherever possible.** If the iCalendar standard has a field
   for something, that field is the source of truth.
4. **Every task is a calcify task.** A reminder created by Siri has no template
   and is still shown and managed, as a one-off task.
5. **Definitions in calcify, tasks in CalDAV.** Anything with no CalDAV
   equivalent, such as templates, lives in calcify's database. CalDAV only ever
   holds real tasks, with nothing hidden in it and no heavy data stored on
   them.
6. **We accept the risk of data loss by other clients.** A third-party client
   might drop calcify's properties when it edits a task. We live with that
   unless testing shows it is common.

## 3. Architecture

![Every task lives in CalDAV; calcify syncs, reacts and serves](images/caldav-storage-architecture.png)

Other clients and calcify meet only at the CalDAV server. A change source
notices that the server may have changed and runs a sync, which brings the
changes into the local copy. The reactor watches the local copy and writes any
follow-up back to CalDAV through it.

- **Sync.** Calcify syncs each task list using sync tokens (RFC 6578), which
  return only the objects that changed since the last sync. A sync runs
  whenever the change source says the server may have changed.
- **Change source.** Decides when to sync. It has two implementations behind
  one interface:
  - **Polling** works on every server. It syncs every 30 to 60 seconds, which
    is also the worst-case delay before a change made in another client reaches
    calcify.
  - **JMAP push** is for servers that also speak JMAP, such as Stalwart, which
    serves the same calendar data over JMAP and CalDAV. Calcify holds open the
    server's JMAP event stream, which announces when calendar data changes, and
    syncs when it does. A slow poll stays on as a safety net. The push only
    says that something changed: reads and writes stay on CalDAV. WebDAV-Push,
    where a server has it, could be a third implementation later.
- **Local copy.** Calcify never asks the CalDAV server to answer a query. It
  loads every task into a local copy and runs all filtering and sorting there.
  CalDAV servers cannot query on custom properties, and a household has few
  enough tasks that holding all of them is cheap. Changes calcify makes itself
  appear in the copy as soon as the server accepts them.
- **Reactor.** Compares each change with the local copy to work out what
  happened to the task. Most changes are bookkeeping: calcify updates the copy
  and sends the change on to the web client. Only completing an instance runs
  something a user configured, its template's completed trigger. Un-completing
  and deleting follow built-in rules (see 6.7). The reactor acts the same
  whether a change came from calcify's client or from someone ticking a box in
  Reminders.

### 3.1 What lives outside CalDAV

Two things. Neither holds tasks; the database holds the definitions that CalDAV
has no equivalent for.

- **Config file.** The CalDAV URL and credentials, sign-in provider settings,
  the admin member, the household's timezone, and which task lists to manage
  (see 3.2).
- **Calcify database.** A small SQLite database holding templates, household
  members, their single sign-on identities, and sessions.
  See 5 and 6.9.

The rule for the database is that it holds definitions and calcify's own
accounts, never tasks. Every task, open or completed, stays in CalDAV, so there
is no second copy of a task to keep in step. The database does need backing up:
losing it loses every template, though all tasks survive in CalDAV.

There is one exception to "definitions and accounts": the database also holds a
single checkpoint time, described in 5.6. It is one value, not a record per
task.

A task points into the database in two places: it names its template and its
assignee by id. If either is removed, the task remains. It shows an unknown
assignee, or acts as a one-off task, until someone changes it.

### 3.2 Task lists

Calcify supports multiple task lists. Each CalDAV task list on the account
appears as a list in calcify, and each has its own sync token. The config file
chooses the lists in one of two ways:

- **Name the lists to manage.** Calcify manages only those. A list someone
  makes later in another client stays out until it is named.
- **Name the lists to leave alone.** Calcify manages every other list on the
  account that can hold tasks, including ones made later. This is also what
  happens when the config names nothing.

A household that wants one chore list, which is what the first web client is
drawn for, names that list. The client shows a list picker only when the
server sends more than one list.

A template names a default list for its instances, and a Create action can
name a different one. If a task is moved to a list calcify does not manage, it
leaves calcify like a deleted task, and the rules in 6.7 apply.

## 4. Data model

### 4.1 Native fields

| Concept | iCalendar field |
| --- | --- |
| Title, notes | `SUMMARY`, `DESCRIPTION` |
| Due and start | `DUE`, `DTSTART` (a day by default; a time is optional and always written with a timezone) |
| Open, done or skipped | `STATUS` (`NEEDS-ACTION`, `COMPLETED`, `CANCELLED`), `COMPLETED` |
| Why a task is blocked | `COMMENT`, read only while the task is blocked (see 6.10) |
| Notification | `VALARM` |
| Priority, tags | `PRIORITY`, `CATEGORIES` |

The standard has a status for a task in progress, `STATUS:IN-PROCESS`.
Calcify does not write it and reads it as open, because Apple Reminders
replaces it with `NEEDS-ACTION` on any edit (see 10.2). In progress is a
calcify property instead (4.2).

Calcify doesn't use `RRULE`. Our repetition would need too many exceptions to
fit it, and writing it would put calcify in a fight with other clients over who
moves a task forward. Every task calcify writes is a single, non-repeating
VTODO with one due date.

### 4.2 Calcify properties

| Property | Value | Purpose |
| --- | --- | --- |
| `X-CALCIFY-TEMPLATE` | template id | The template this task is an instance of |
| `X-CALCIFY-PREV` | UID of a task in any list | The instance whose action created this one |
| `X-CALCIFY-ASSIGNEE` | member id, e.g. `dan` | Who the task is assigned to |
| `X-CALCIFY-STATE` | `in-progress` or `blocked` | Where an open task stands (see 6.10). Absent on a task that is simply to do |
| `X-CALCIFY-ONE-TIME` | `yes` | An instance made by "Do one now". Completing or skipping it runs no actions (see 6.7) |

A task with no `X-CALCIFY-TEMPLATE` is a one-off task. The chain uses calcify's
own property rather than `RELATED-TO`, because `RELATED-TO` defaults to a
parent link and clients may show it as subtasks. The predecessor's UID is
looked up across all lists, since a Create can put an instance in a different
list.

A task is identified by its list and its UID, the standard iCalendar UID.
Calcify has no ID scheme of its own.

### 4.3 Encoding rule

All calcify properties are short scalar values in plain text, with no commas,
semicolons or newlines. Structured configuration lives in calcify's database,
never on a task. Free text a person types, such as the reason a task is
blocked, goes in a native text field, which servers and libraries already
escape correctly.

Testing showed why structured data does not belong in CalDAV. Radicale silently
truncates a custom property at its first unescaped comma and still answers `201
Created`, and the `icalendar` library does not unescape unknown properties when
reading. Base64 works around both, but with templates in the database there is
nothing left to encode.

## 5. Templates

A template defines one kind of task, and every task calcify creates is an
instance of one. All configuration lives on the template, in calcify's
database. An instance in CalDAV carries only its template, the instance before
it, and its assignee.

### 5.1 What a template holds

A template holds:

- **Task fields.** Title, notes, priority, tags, notification, and the default
  list for its instances.
- **A schedule.** The date each next instance is for (see 5.4).
- **A due rule.** How long after the schedule's date an instance is due: the
  same day, a number of days or weeks later, or no deadline (see 5.4).
- **An assignee rule.** Who gets each new instance: one member, the members
  of a rotation in order, or nobody (see 6.3).
- **A completed trigger.** The actions to run, in order, when an instance is
  completed.

### 5.2 Trigger

Calcify has one trigger: an instance being completed, whichever client did it.
It runs the template's actions in order, so one completion can, for example,
create the next instance and a follow-up task at once. There is no trigger for
a task coming due, because no chore needs one yet; overdue tasks are left to
people (see 6.4). The one exception is a one-time instance (see 6.7):
completing it runs nothing.

### 5.3 Actions

An action either creates a task or updates one.

| Action | Does |
| --- | --- |
| Create | Creates an instance of a template, which can be the template itself. It sets when the new instance is due (that template's schedule and due rule, or an offset such as 4 hours) and its list (that template's list unless the action names another). The assignee comes from that template's assignee rule |
| Update | Changes fields on open instances of a template, such as reassigning them |

### 5.4 Schedules

A schedule gives each instance one date, its **schedule date**. The template's
due rule turns that into the due date written to CalDAV.

| Schedule | Schedule date of the next instance | Example |
| --- | --- | --- |
| Calendar | The next point of a repeating calendar pattern, stored on the template as an RRULE-style rule and never written to CalDAV | Bins out every Tuesday |
| After completion | Completion time plus a duration of days, weeks or months | Water plants 4 days after last done |
| None | The day the instance is made | Start dishwasher: always available |

| Due rule | Due date | Example |
| --- | --- | --- |
| Same day | The schedule date | Bins out every Tuesday |
| A window of days or weeks | The schedule date plus the window | Rent on the 10th, due a week after: due the 17th |
| No deadline | None. The task has no `DUE` | Start dishwasher |

An instance gets a `DUE` and nothing else: chores never write `DTSTART`. The
schedule date is not stored on the task. When the web client shows a task
before it is due is a matter for the client alone, and it can work the
schedule date out again as the due date less the template's window. The first
client shows every open task.

**Which point comes next.** On a calendar schedule the next instance takes
the first point after the later of two days: the day the last instance was
completed, and that instance's due date less the window. So a chore done late
skips ahead and does not come straight back, and a chore done early does not
repeat the date it was just done for. When the last instance has no due date,
only the completion day counts.

**Calendar details.**

- A day of the month that a short month lacks (the 29th to the 31st) falls
  back to that month's last day.
- A pattern may carry a weekend rule: keep the date, or move it to the weekday
  before or the weekday after. This is a field beside the pattern, because an
  RRULE cannot say it for dates that cross into another month.
- A pattern that counts from its first date, such as every 4 weeks, has no
  first date until the chore is started. Starting the chore sets it.

**No deadline with a calendar schedule.** The next instance is made when the
last one is completed, like any other, and carries no date. The schedule date
then only matters once the client can hide a task until that date, which the
first client does not do.

### 5.5 Instance chain

Each instance an action creates names the instance that triggered it in
`X-CALCIFY-PREV`. Calcify never changes or deletes a completed or skipped
instance, so the chain of instances is the full history.

### 5.6 Firing exactly once

A new instance's UID is derived from the triggering instance, the action, and
the trigger time (its `COMPLETED` value). It is created with `If-None-Match:
*`, so a second attempt after a restart or a repeated poll fails harmlessly on
the server. No local record of fired actions is needed. Tasks that people
create, such as one-off tasks and a template's first instance, get a random
UUID instead.

Derived UIDs alone can't tell a follow-up that was never created from one that
a person deleted, and a deleted chore must stay stopped (6.7). So calcify saves
one checkpoint time in its database: every completion before it has been
handled. On start, calcify runs the actions of instances completed at or after
the checkpoint, and no others. On its first start there is no checkpoint, so it
runs nothing and saves the current time.

### 5.7 Concurrent edits

Every write sends the task's ETag with `If-Match`. If another client changed
the task in the meantime, the server refuses, and calcify re-reads the task and
reapplies its change. CalDAV has no transactions, so an action that takes two
writes is ordered to be safe to repeat. Skip, for example, creates the next
instance first, with its derived UID, and then cancels the open one.

## 6. Features

### 6.1 Repeating chores

Repetition is a Create that points at its own template. A Create always makes a
new instance, even if the template already has open ones, so a template can
have any number of open instances. The template's schedule (see 5.4) sets when
each next instance is due.

### 6.2 Follow-up tasks

1. Template **Start dishwasher**: no schedule. Its completed trigger runs two
   Creates: its own next instance, and an instance of **Empty dishwasher** due
   in 4 hours and assigned to dan.
2. Template **Empty dishwasher**: no schedule and no actions. It exists only to
   be created by the first template.
3. Someone ticks "Start dishwasher" in Reminders. On the next sync, calcify
   creates a fresh "Start dishwasher" and an "Empty dishwasher" whose `VALARM`
   makes phones notify in 4 hours, without calcify being involved.

If someone starts the dishwasher again before the first "Empty dishwasher" is
done, calcify creates a second one.

### 6.3 Assignment

`X-CALCIFY-ASSIGNEE` names one household member by a stable id that never
changes, even if the member is renamed. Members are unrelated to CalDAV
identities: calcify talks to the server with one shared account for the
household, and "who" is purely calcify's concept. One account is the decision
for now. Per-member accounts would mean holding several sets of credentials and
merging lists, and can be revisited if the project heads that way.

We do not use the native `ATTENDEE` and `ORGANIZER` fields. They require email
identities and can cause the server to send invitation emails.

Unassigned tasks, including everything created outside calcify, are shown as
unassigned. An unassigned task is open to anyone: a member claims it by setting
themselves as its assignee.

An instance gets its assignee from its template's assignee rule (see 5.1): one
member, the next member in a rotation, or nobody, which is how a "whoever
wants it" chore works. The rule belongs to the chore and not to the action
that made the instance, so a chore is assigned the same way whether it
repeats, is started by hand or follows from another chore. A rotation picks
the member after the assignee of the template's newest instance, so it keeps
no state of its own; reassigning that instance by hand changes who is next.
One-time instances (see 6.7) are left out of that count.

### 6.4 Overdue Task Management

A task is overdue once its due day has passed. On the timescale of a chore a
due date is a day, not a moment, so overdue is worked out from the date and
nothing fires when a task becomes overdue. What to do about an overdue task is
a person's choice, made in calcify's client:

| Choice | Does |
| --- | --- |
| Leave it | The task stays open and shows as overdue |
| Postpone | Moves the task to a new due date. A task due at a time of day keeps that time |
| Skip | Marks the task CANCELLED and creates the template's next instance at the following point of its schedule |

Postponing never changes the template's schedule. On a calendar schedule the
next instance still follows the rule in 5.4, which counts from the postponed
due date, so postponing past a point does not leave two instances close
together. On an after-completion schedule later instances already move,
because each is due an interval after the one before it was done. To move a
calendar schedule for good, edit the template (6.6).

**Undoing a skip.** A skip can be taken back in calcify's client. The skipped
task goes back to open, and the instance the skip created is deleted under the
same rule as un-completing (see 6.7): only if nobody has changed it since.

### 6.5 History

A template's history is the chain of its completed and skipped instances (see
5.5), which the local copy already holds. This relies on clients not purging
old completed tasks, which is untested.

The client reads finished tasks, meaning completed and skipped ones, with one
call (see 7.3). It takes a time to look back to and, optionally, one
template. That one call serves three views: what was done today, a chore's
history, and when a chore was last done. Finished tasks stay off the event
stream (see 7.1); the client asks again when a task leaves the open set.

### 6.6 Template edits

An edit to a template always affects the instances created afterwards. Each
edit also says whether to change the open instances too. If it does, calcify
rewrites what the edit touched on them: task fields such as the title and
notes, the due date if the schedule or due rule changed, and the assignee if
the assignee rule changed. This overwrites any change someone made to those
fields in another client. The choice is made per edit, so there is no setting
for it on the template.

Before saving a schedule the client can ask the server what dates it would
give (see 7.3), so the person sees the next few due dates while editing. The
server works them out so that the client holds no second copy of the date
rules.

Actions are read from the template when they run, so changes to them always
take effect from then on.

### 6.7 Un-completing and deleting

Two changes made in any client follow fixed rules rather than template
triggers.

**Un-completing.** Someone ticks "Start dishwasher" by mistake, calcify creates
the follow-ups, and then they untick it. When a completed instance goes back to
open, calcify deletes the instances that completion created, found by their
`X-CALCIFY-PREV`. Each delete carries the ETag calcify wrote, so the server
refuses it if the instance has changed since. A follow-up that someone already
edited or completed is left as an ordinary task, and nothing else is affected.
Completing the instance again fires its trigger as normal: the new completion
time gives the new instances new UIDs. If a follow-up was kept, this can leave
two of it open. That is rare, and a person can delete one.

Calcify keeps the ETags it wrote in memory only. After a restart it has none,
so un-completing an instance that was completed before the restart deletes
nothing: every follow-up is kept, and completing the instance again leaves two
open. This is an accepted limit. Keeping one follow-up too many is safer than
deleting one that somebody edited.

**Deleting.** Deleting an open instance stops that chore. Calcify creates
nothing to replace it, so a chore can be stopped from any client, including a
phone. Cancelling an instance in another client has the same effect. A template
left with no open instances shows in calcify as not running, with a Start
button that creates a fresh instance.

**Do one now.** A member can make one extra instance of a chore by hand, for a
chore that is running or one that is stopped. The instance is marked
`X-CALCIFY-ONE-TIME`. Completing or skipping it runs no actions, so it never
adds a second chain to a running chore and never restarts a stopped one. It
still counts in the chore's history. Start is different: it makes an ordinary
instance, whose completion carries the chore on.

**State after un-completing.** Completing a task leaves its in-progress or
blocked marker in place (see 6.10), so a task that is un-completed returns to
the state it was in.

### 6.8 Tasks created elsewhere

A task created in Siri or another client has no template. Calcify shows it and
can assign it, but no actions run on it. Attaching an existing task to a
template, and importing repeating tasks from other clients, are later features.

### 6.9 Sign-in

Members sign in to calcify only through single sign-on with OpenID Connect
(OIDC), against an identity provider the household already runs. Passwords are
left out for now, and can be added if calcify is ever used by more than one
household.

A member is created the first time someone signs in, and is identified by the
provider's `sub` claim, so renaming an account keeps the same member. Deciding
who may sign in is the provider's job. The config file names the admin member,
who can list, rename and remove members.

The member record is what tasks are assigned to. Signing in to calcify is
unrelated to the CalDAV account: members never see or need the CalDAV
credentials.

The planned choices: OIDC through the Authlib library, and sessions stored as
rows in calcify's database.

### 6.10 In progress and blocked

An open task is in one of three states: to do, in progress or blocked. The
state is calcify's own, stored in `X-CALCIFY-STATE` (see 4.2), and other
clients show all three as an open task. It only counts while the task's
`STATUS` is `NEEDS-ACTION`: a completed or cancelled task has no state,
whatever the property says.

| Change | Does |
| --- | --- |
| Start | Sets the state to in progress |
| Block | Sets the state to blocked. Takes an optional reason, a short line of free text, written to `COMMENT` |
| Unblock | Sets the task back to to do and removes the reason. Being unblocked does not mean the task is started |
| Back to to do | Removes the property |

- **The reason is plain text.** A task cannot yet wait on another task, and
  nothing unblocks by itself.
- **`COMMENT` is read as the reason only while the task is blocked.** A
  `COMMENT` another client wrote on a task that is not blocked is left alone.
- **Completing does not clear the state.** Calcify writes `STATUS` and leaves
  the property, as Reminders does (see 10.2), so un-completing behaves the
  same from either client.
- **No record of each step.** Calcify does not keep who started or blocked a
  task, or when.

## 7. API surface

The web client reads all state from one server-sent event (SSE) stream and
changes it through a small set of mutation calls. There are no list or query
GETs for tasks: the stream opens with the full current state, then sends every
change while the client stays connected. A few GETs remain for data that is not
part of the open state, such as finished tasks.

Every path in 7.1 to 7.3 sits under `/api`, so the stream is `GET
/api/events`. The sign-in paths are the exception and sit under `/auth`.
Everything else on the server belongs to the front end (see 7.4).

The client never talks to CalDAV. The server holds the CalDAV credentials, the
templates, the member accounts and the local copy, so it is the natural place
to serve state from. It also has to run anyway, because template actions must
fire when no client is open.

### 7.1 Event stream

`GET /events` returns `text/event-stream`. The first event is a snapshot;
everything after it is a change.

| Event | Data | Sent when |
| --- | --- | --- |
| `snapshot` | members, lists, templates, every open task, the household's timezone | First event on every connection, reconnects included |
| `task.upserted` | the whole task, with its ETag | A task is created or changed, by calcify or another client. A new instance arrives this way |
| `task.removed` | uid, list, reason (`completed`, `skipped` or `deleted`) | A task leaves the open set |
| `template.upserted`, `template.removed` | the template | A template is created, changed or deleted |
| `list.upserted`, `list.removed` | the list | A task list appears, changes or goes away on the account |
| `member.upserted`, `member.removed` | the member | A member is added, renamed or removed |

- **Whole objects, not patches.** Every upsert carries the full task, so the
  client replaces what it holds and never merges partial changes.
- **Open tasks only.** Completed tasks leave the stream with `task.removed`.
  Completed and skipped instances, which make up history, never appear on it.
  The client reads them with the finished-tasks call (see 7.3).
- **Managed lists only.** The stream carries the lists calcify manages (see
  3.2) and their tasks.
- **The timezone** is the one in the config file. The client uses it to decide
  what "today" and "overdue" mean, so every member sees the same day.
- **Reconnects.** Every connection, reconnects included, starts with a fresh
  snapshot, and the client replaces whatever it held. The server keeps no event
  log, sends no SSE `id` and ignores `Last-Event-ID`.
- **Keep-alive.** The server sends an SSE comment about every 20 seconds so
  proxies do not close an idle stream.
- **Size.** The snapshot is bounded by the open tasks, which the server already
  holds in memory, so a large first payload is acceptable.

### 7.2 Mutations

Each call returns the new ETag once the CalDAV write succeeds. The resulting
state also arrives on the stream, which stays the client's single source of
state. It arrives straight away: calcify's own writes update the local copy as
soon as the server accepts them, with no wait for a sync.

| Call | Does |
| --- | --- |
| `POST /lists/{list}/tasks` | Create a one-off task, with an optional assignee |
| `PATCH /lists/{list}/tasks/{uid}` | Change fields, including the state and the blocked reason (see 6.10). Sends the task's ETag as `If-Match`; a stale ETag returns `412` |
| `POST /lists/{list}/tasks/{uid}/complete` | Complete a task. Its template's actions run immediately instead of waiting for the next poll |
| `POST /lists/{list}/tasks/{uid}/reopen` | Set a completed task back to open. Takes `If-Match`. The task returns to the stream with `task.upserted`, and the un-completing rule in 6.7 runs immediately |
| `POST /lists/{list}/tasks/{uid}/postpone` | Move a task to a new due date |
| `POST /lists/{list}/tasks/{uid}/skip` | Cancel a task and create its template's next instance. Returns the instance it created |
| `POST /lists/{list}/tasks/{uid}/unskip` | Take a skip back (see 6.4). Takes `If-Match`. The task returns to the stream with `task.upserted` |
| `DELETE /lists/{list}/tasks/{uid}` | Delete a task. Also takes `If-Match` |
| `POST /templates`, `PATCH /templates/{id}`, `DELETE /templates/{id}` | Create, change or delete a template. A `PATCH` says whether to change the open instances too (see 6.6) |
| `POST /templates/{id}/instances` | Create an instance of a template: the Start button for a template that isn't running, or, with `one_time`, "Do one now" (see 6.7) |

### 7.3 Other calls

| Call | Returns |
| --- | --- |
| `GET /tasks/finished` | Completed and skipped tasks, newest first. Takes `since`, a time to look back to, and optionally `template`, to return one chore's tasks only |
| `GET /lists/{list}/tasks/{uid}/history` | Earlier instances in the task's chain, newest first |
| `POST /schedules/preview` | The next few schedule dates and due dates a schedule and due rule would give, counted from a given day. Saves nothing |
| `POST /auth/logout`, OIDC callback | Sign-in. Sets a session cookie. Under `/auth`, not `/api` |
| `GET /me` | The signed-in member, and whether they are the admin |
| `GET /status` | How syncing is going, for any member: how many sync passes have finished since calcify started; when the last one began, whether it was complete and what caused it (a push announcement, the push stream opening, a poll, or a write the server refused because calcify's copy was out of date); and, where JMAP push is set up, whether its stream is connected and has proved healthy |
| `GET /members` | Every member. Admin only |
| `PATCH /members/{id}` | Rename a member; the id does not change. Admin only |
| `DELETE /members/{id}` | Remove a member; tasks assigned to them keep the id. Admin only |

### 7.4 Auth and the client

Calcify serves its own front end from the same server, so everything is
same-origin. Sign-in sets an `HttpOnly`, `SameSite=Strict` session cookie,
which every call and the stream use. `SameSite=Strict` is the CSRF defense, so
mutations need no separate CSRF token.

The built front end is served at `/`. A path that is not under `/api` or
`/auth` and is not one of the front end's files returns its index page, so the
client's own routes survive a reload. A sign-in that fails sends the browser
to a page of the front end that says so in plain words, not to a JSON error.

The front end opens the stream with `fetch()` and parses SSE frames itself
rather than using `EventSource`, since we own the client. Because every
connection starts with a snapshot, reconnecting is a plain retry loop.

Bearer tokens can be added later if a native or off-origin client ever needs
one.

## 8. Code structure

The server is one Python package, `calcify`, split so that only one module
talks to CalDAV and only one knows the iCalendar format. Everything else works
on plain model objects. Dependencies point down the diagram: a module may use
the ones below it, never the ones above.

![Only state talks to CalDAV, and every dependency points down](images/caldav-storage-modules.png)

The reactor writes through state like every other module, so state is the one
place where CalDAV and the local copy can drift apart. The change sources only
tell state when to sync. The api needs no link to the reactor: a completion
made through the api reaches the reactor as a change published by state.

## 9. Library

**python-caldav 3.7.0**, with `icalendar` 7 underneath.

- It is the only maintained full CalDAV client for Python.
- It has an async client (`caldav.aio`), which fits FastAPI.
- It exposes the raw `icalendar` component, which is how we read and write
  custom properties.
- It supports sync tokens and ETags.

The alternative, building on `httpx` and `icalendar` directly, means re-solving
server discovery and per-server quirks for no clear gain.

## 10. What has been tested

A throwaway spike ran on Python 3.15 on aarch64 against a local Radicale.

| Check | Result |
| --- | --- |
| python-caldav and `lxml` install on Python 3.15 / aarch64 | Works |
| Async client connects, creates a list, reads and writes tasks | Works |
| Plain scalar `X-CALCIFY-*` property round-trips | Yes |
| `RRULE` and `CATEGORIES` kept alongside custom properties | Yes |
| Sync token returns only changed objects | Yes |
| Raw JSON in a custom property | Truncated at first comma by Radicale |
| Base64 JSON in a custom property | Round-trips |

### 10.1 Stalwart

calcify's test suite runs against a real Stalwart v1.2.2 on every push (the
`stalwart` job in CI). No separate check script was written: the suite covers
each check planned for phase 0. Last confirmed on 2026-12-31.

| Check | Result | Where |
| --- | --- | --- |
| Discover the lists that hold tasks | Works | `tests/store/test_lists.py` |
| Create, read, edit and delete a task with the three `X-CALCIFY-*` properties | Works | `tests/store/test_load.py`, `tests/store/test_write.py` |
| A sync token returns only what changed | Yes | `tests/store/test_sync.py` |
| A made-up token, or one older than the latest | calcify falls back to a full sync | `tests/store/test_sync.py` |
| `If-Match` with a stale ETag | Refused; calcify reports a conflict | `tests/store/test_write.py` |
| `If-None-Match: *` on a second create | Refused; calcify reports a conflict | `tests/store/test_write.py` |
| All-day `DUE`, and a timed `DUE` with a timezone | Both read back right | `tests/store/test_load.py`, `phase_tests/test_phase_1.py` |
| An app password works for CalDAV and for the JMAP event stream | Yes | `tests/sources/test_jmap_push_stalwart.py` |
| A task written over CalDAV is announced on the JMAP event stream | Yes | `tests/test_caldav_premises.py` |
| A change by another account in a list calcify's account owns and shares | Announced | `tests/sources/test_jmap_push_stalwart.py` |

A list owned by another account and shared with calcify's account is not
announced on calcify's stream. Polling covers such a list. This one was found
by a throwaway script while planning phase 4 (`docs/plans/phase-4/README.md`,
1.6), not by a test in the suite.

A token that Stalwart itself lets expire has not been seen. The suite scripts
a refused token instead, and calcify falls back to a full sync.

### 10.2 Apple Reminders

Run by hand on 2026-12-31: Reminders on iOS 27.3.1, against Dan's Stalwart, on
one test task that carried the three `X-CALCIFY-*` properties.

| Action in Reminders | What it wrote | `X-CALCIFY-*` |
| --- | --- | --- |
| Rename | Rewrites the whole object. Same UID and resource name | Kept |
| Set a due date and time | `DUE` and `DTSTART` at the same moment, both with a `TZID`, a `VTIMEZONE`, and a `VALARM` with an absolute `TRIGGER` at that moment | Kept |
| Complete | `STATUS:COMPLETED`, `COMPLETED` and `PERCENT-COMPLETE:100`. `DUE` and the `VALARM` stay | Kept |
| Un-complete | `STATUS:NEEDS-ACTION`. `COMPLETED` and `PERCENT-COMPLETE` are removed | Kept |
| Delete | Deletes the object from the server. It is not marked `CANCELLED` | n/a |

A second run the same day, on a task that carried `STATUS:IN-PROCESS`, a
`COMMENT` and a fourth, made-up `X-CALCIFY-*` property:

| Action in Reminders | `STATUS:IN-PROCESS` | `COMMENT` | Fourth `X-CALCIFY-*` |
| --- | --- | --- | --- |
| Rename | Replaced with `NEEDS-ACTION` | Kept | Kept |
| Complete, then un-complete | n/a | Kept | Kept |

So in progress cannot live in `STATUS`, and a calcify property beside a
`COMMENT` can carry blocked and its reason (see 6.10).

## 11. What has not been tested

These were the main risks. Four of the six are now answered; 3 and 4 remain.

1. **Stalwart.** Answered: see 10.1. Sync tokens, `VTODO` and custom
   properties all work.
2. **Apple Reminders editing a calcify task.** Answered: see 10.2. The
   `X-CALCIFY-*` properties survive a rename, a due date, a completion and an
   un-completion.
3. **Clients deleting old completed tasks.** Whether any common client or
   server purges completed tasks after a period. History is the chain of
   completed instances, so a purge would cut it.
4. **Completed instances piling up.** Every repetition leaves a completed task
   behind. Check how that looks in Reminders' completed view after months of
   use.
5. **Stalwart JMAP push.** Whether a task changed through CalDAV, by Reminders
   for example, makes Stalwart announce a change on its JMAP event stream, and
   whether an app password works for JMAP. The first part is answered by
   reading Stalwart's source at v1.2.2, without running it: any calendar
   object written over CalDAV, a task included, is announced as a
   `CalendarEvent` state change for the account. The announcement does not
   say which task or list changed. The tests in 10.1 have since confirmed it
   on a running server, with an app password. A list another account owns and
   shares with calcify's account is not announced.
6. **Due versus alert in Apple Reminders.** Answered: see 10.2. In iCalendar,
   `DUE` is when a task is due and a `VALARM` is its alert. Reminders writes
   both for a set time, at the same moment, so overdue can be worked out from
   `DUE`.

Two earlier risks no longer apply now that calcify writes no `RRULE`: how
Reminders completes a repeating task, and other clients rolling repeating tasks
forward without writing `COMPLETED`.

## 12. Open questions

1. **History if clients purge.** History is the chain of instances in CalDAV.
   If testing shows clients purge old completed tasks, history needs a copy in
   the database.
2. **Per-member CalDAV accounts.** One shared account is the decision for now
   and may be revisited.
3. **When a task shows up.** The first client shows every open task. Hiding a
   task until some days before it is due, and a "coming up" view, are for the
   client to decide and need nothing new from the server (see 5.4).
4. **Waiting on another task.** A blocked task carries only a line of text.
   Naming the task it waits on, and unblocking when that task is done, are not
   designed.
5. **A record of each step.** Who started or blocked a task, and when, is not
   kept (see 6.10).

Decided since the first draft: tasks completed today are not on the stream.
The client reads them with the finished-tasks call (see 6.5).
