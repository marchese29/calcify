# CalDAV as calcify's storage layer

Date: 2026-11-21 (revised 2026-12-29)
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
  the admin member, and any task lists to leave alone.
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
appears as a list in calcify, and each has its own sync token. By default
calcify manages every list on the account that can hold tasks; the config file
can exclude some. A template names a default list for its instances, and a
Create action can name a different one.

## 4. Data model

### 4.1 Native fields

| Concept | iCalendar field |
| --- | --- |
| Title, notes | `SUMMARY`, `DESCRIPTION` |
| Due and start | `DUE`, `DTSTART` (a day by default; a time is optional and always written with a timezone) |
| Open, done or skipped | `STATUS` (`NEEDS-ACTION`, `COMPLETED`, `CANCELLED`), `COMPLETED` |
| Notification | `VALARM` |
| Priority, tags | `PRIORITY`, `CATEGORIES` |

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
never on a task.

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
- **A schedule.** Where the next instance's due date falls (below).
- **A completed trigger.** The actions to run, in order, when an instance is
  completed.
- **Settings**, such as whether edits to the template apply to its open
  instances (see 6.6).

### 5.2 Trigger

Calcify has one trigger: an instance being completed, whichever client did it.
It runs the template's actions in order, so one completion can, for example,
create the next instance and a follow-up task at once. There is no trigger for
a task coming due, because no chore needs one yet; overdue tasks are left to
people (see 6.4).

### 5.3 Actions

An action either creates a task or updates one.

| Action | Does |
| --- | --- |
| Create | Creates an instance of a template, which can be the template itself. It sets when the new instance is due (the template's schedule, or an offset such as 4 hours), its list (the template's list unless the action names another) and its assignee (a fixed member, the next member in a rotation, or nobody) |
| Update | Changes fields on open instances of a template, such as reassigning them |

### 5.4 Schedules

| Schedule | Next due date | Example |
| --- | --- | --- |
| Calendar | The next point of a repeating calendar pattern, stored on the template as an RRULE-style rule and never written to CalDAV | Bins out every Tuesday |
| After completion | Completion time plus a duration | Water plants 4 days after last done |
| None | No due date | Start dishwasher: always available |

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
themselves as its assignee. For instances, the Create action that makes them
sets the assignee: a fixed member, the next member in a rotation, or nobody,
which is how a "whoever wants it" chore works. A rotation picks the member
after the previous instance's assignee, so it keeps no state of its own;
reassigning an instance by hand changes who is next.

### 6.4 Overdue Task Management

A task is overdue once its due day has passed. On the timescale of a chore a
due date is a day, not a moment, so overdue is worked out from the date and
nothing fires when a task becomes overdue. What to do about an overdue task is
a person's choice, made in calcify's client:

| Choice | Does |
| --- | --- |
| Leave it | The task stays open and shows as overdue |
| Postpone | Moves the task to a new due date |
| Skip | Marks the task CANCELLED and creates the template's next instance at the following point of its schedule |

Postponing never changes the template's schedule. On a calendar schedule the
next instance is due at the first point after the postponed date, so
postponing past a point does not leave two instances close together. On an
after-completion schedule later instances already move, because each is due
an interval after the one before it was done. To move a calendar schedule for
good, edit the template (6.6).

### 6.5 History

A template's history is the chain of its completed and skipped instances (see
5.5), which the local copy already holds. The client reads it with `GET
/lists/{list}/tasks/{uid}/history` (see 7.3). This relies on clients not
purging old completed tasks, which is untested.

### 6.6 Template edits

Editing a template applies to its open instances straight away. Calcify
rewrites their task fields and, if the schedule changed, works out their due
dates again from the new schedule. This overwrites any change someone made to
those fields in another client. A setting on the template turns this off, so
that edits affect only instances created afterwards.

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

## 7. API surface

The web client reads all state from one server-sent event (SSE) stream and
changes it through a small set of mutation calls. There are no list or query
GETs for tasks: the stream opens with the full current state, then sends every
change while the client stays connected. A few GETs remain for data that is not
part of the open state, such as history.

The client never talks to CalDAV. The server holds the CalDAV credentials, the
templates, the member accounts and the local copy, so it is the natural place
to serve state from. It also has to run anyway, because template actions must
fire when no client is open.

### 7.1 Event stream

`GET /events` returns `text/event-stream`. The first event is a snapshot;
everything after it is a change.

| Event | Data | Sent when |
| --- | --- | --- |
| `snapshot` | members, lists, templates, every open task | First event on every connection, reconnects included |
| `task.upserted` | the whole task, with its ETag | A task is created or changed, by calcify or another client. A new instance arrives this way |
| `task.removed` | uid, list, reason (`completed`, `skipped` or `deleted`) | A task leaves the open set |
| `template.upserted`, `template.removed` | the template | A template is created, changed or deleted |
| `list.upserted`, `list.removed` | the list | A task list appears, changes or goes away on the account |
| `member.upserted`, `member.removed` | the member | A member is added, renamed or removed |

- **Whole objects, not patches.** Every upsert carries the full task, so the
  client replaces what it holds and never merges partial changes.
- **Open tasks only.** Completed tasks leave the stream with `task.removed`.
  Completed and skipped instances, which make up history, never appear on it.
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
| `PATCH /lists/{list}/tasks/{uid}` | Change fields. Sends the task's ETag as `If-Match`; a stale ETag returns `412` |
| `POST /lists/{list}/tasks/{uid}/complete` | Complete a task. Its template's actions run immediately instead of waiting for the next poll |
| `POST /lists/{list}/tasks/{uid}/reopen` | Set a completed task back to open. Takes `If-Match`. The task returns to the stream with `task.upserted`, and the un-completing rule in 6.7 runs immediately |
| `POST /lists/{list}/tasks/{uid}/postpone` | Move a task to a new due date |
| `POST /lists/{list}/tasks/{uid}/skip` | Cancel a task and create its template's next instance |
| `DELETE /lists/{list}/tasks/{uid}` | Delete a task. Also takes `If-Match` |
| `POST /templates`, `PATCH /templates/{id}`, `DELETE /templates/{id}` | Create, change or delete a template |
| `POST /templates/{id}/instances` | Create an instance of a template, such as the Start button for a template that isn't running. A convenience: nothing else in the design depends on it |

### 7.3 Other calls

| Call | Returns |
| --- | --- |
| `GET /lists/{list}/tasks/{uid}/history` | Earlier instances in the task's chain, newest first |
| `POST /auth/logout`, OIDC callback | Sign-in. Sets a session cookie |
| `GET /me` | The signed-in member |
| `GET /status` | How syncing is going, for any member: how many sync passes have finished since calcify started; when the last one began, whether it was complete and what caused it (a push announcement, the push stream opening, a poll, or a write the server refused because calcify's copy was out of date); and, where JMAP push is set up, whether its stream is connected and has proved healthy |
| `GET /members` | Every member. Admin only |
| `PATCH /members/{id}` | Rename a member; the id does not change. Admin only |
| `DELETE /members/{id}` | Remove a member; tasks assigned to them keep the id. Admin only |

### 7.4 Auth and the client

Calcify serves its own front end from the same server, so everything is
same-origin. Sign-in sets an `HttpOnly`, `SameSite=Strict` session cookie,
which every call and the stream use. `SameSite=Strict` is the CSRF defense, so
mutations need no separate CSRF token.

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
3. **Recently completed tasks on the stream.** The stream drops a task once it
   is done. Whether the client should still show today's completed tasks, and
   so whether the snapshot carries them, is not decided.
