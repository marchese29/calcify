# E3.2 Templates in the database: epic plan

Epic: `calcify-skx.2` (lane Server). Date: 2026-12-30.

This epic stores templates, makes `POST`, `PATCH` and `DELETE /templates` real,
sends `template.*` events, fills `snapshot.templates`, and gives the reactor
its database side (`Definitions` and `Checkpoint`). Nothing runs a template
yet. `POST /templates/{id}/instances` stays a stub for E3.8.

It ranks below the [design](../../design/2026-11-21-caldav-storage.md) and the
[phase plan](README.md), whose sections 1.2, 1.6, 1.7 and 3 it follows. Numbers
in brackets are design sections. It is planned against `main` at `42d24fe`,
which has the contract story. `docs/decisions/phase-3/` does not exist yet. A
decision file another lane adds there binds this epic too.

## 1. Stories

Each is stacked on the one before.

| Key | Story | Track |
| --- | --- | --- |
| S1 | Store templates in the database | full |
| S2 | Give the reactor its definitions and checkpoint | light |
| S3 | Send templates on the event stream | full |
| S4 | Create a template | full |
| S5 | Change and delete a template | full |

S2 is light because the contract fixes both protocols and all it adds is one
single-row table and two thin adapters. S1 fixes a stored format that every
later release must read. S3 holds the ordering between a change and its
telling. S4 and S5 decide what a body means and the order of refusals.

**Files this epic may touch**

- `src/calcify/db/`.
- `src/calcify/api/`: `templates.py`, `context.py`, `events.py`, `wire.py`,
  `refusals.py`, `__init__.py`, and the two new modules in section 2.
- `src/calcify/app.py`: only what builds the `Context`. E3.5 wires the reactor.
- `tests/db/`, `tests/conftest.py`, `tests/support/api.py`,
  `tests/test_api_stubs.py`, `tests/test_api_events.py`,
  `tests/test_api_wire.py`, new `tests/test_api_templates.py` and
  `tests/test_api_template_catalog.py`, and the refusal cases in
  `tests/test_api_tasks.py`.
- `README.md`: the "Status" paragraph only.

Not `calcify.model`, `calcify.state`, `api/schemas.py`, `phase_tests/` or
`docs/design/`. A story that needs another file raises it for triage.

## 2. How it is built

**Storage.** A `templates` table with `id TEXT PRIMARY KEY` and one text column
holding the rest of the template as JSON. Calcify always reads a template
whole and never queries inside one, so columns or an actions table would add
joins and gain nothing. The encoding is private to a new module in
`calcify.db`:

- It does not reuse the wire shapes: `calcify.db` never imports `calcify.api`,
  and a change to the API must not change what is stored.
- Each member of a union is stored with a `kind`. A field that is `KEEP` is
  left out; `null` means "clear". Dumping the dataclasses as they are is a
  trap: `KEEP` is an enum whose value is 1, which reads back as priority 1.
- Durations are stored as their ISO 8601 text, dates and times as ISO text.
- Reading builds the model types, so a stored schedule meets E3.3's checks. No
  template can be stored before those checks are in a release, so a row that
  can't be read is an error and is not skipped.

**`Database` gains** `templates()` (ordered by id, as `members()` is),
`template(id)` (`None` if unknown), `add_template`, `replace_template` and
`remove_template`. The last two raise a new `NoSuchTemplate`. All block and
use the existing lock. Deleting deletes the row.

**Migrations** are appended to `MIGRATIONS`, one in S1 and one in S2. No other
epic of the phase adds one.

**The catalog.** `TemplateCatalog`, in a new `api/template_catalog.py`,
implements `TemplateFeed` and is the one way the api changes templates. It is
built like `Membership`: one `asyncio.Lock` held over a change and its telling,
and over a read and its subscribing, with `Changes` as the queue. Its changes
are the model's `TemplateChange`, not events, because the reactor reads them
too. It offers:

- `subscribe()`
- `add(template)`
- `change(template_id, change)`, where `change` is a plain function from the
  held template to the new one. The read, the function and the write happen
  under one lock, which is what makes the last `PATCH` win field by field.
- `remove(template_id)`

`Context` gets it as a required field, `templates`, after `membership`.

**From the wire to the model** is a new pure module,
`api/template_bodies.py`. `api/wire.py` keeps its one direction, model to wire.

**Checking ids.** The handler reads the ids of the current lists, members and
templates once, before it calls the catalog, and passes them to the pure
functions. For `PATCH` those run inside `change`, so an unknown template is 404
before any 422 of an id or a schedule. A list, member or template that goes
away between the check and the write leaves the same state as one that goes
just after, which the phase plan allows.

**Refusals** go in `api/refusals.py`, so that E3.8 has them too:

| Raised | Answer |
| --- | --- |
| `NoSuchTemplate` | 404 |
| `InvalidSchedule`, and a new `UnknownId` for a list, member or template that a body names | 422 |

`UnknownId` is not `NotFound`, which is 404. `ValueError` is never caught as
such: any other one is a bug and stays a 500.

## 3. The stories

### S1. Store templates in the database

The table, its migration, the encoding, the five methods and `NoSuchTemplate`.

1. A template with every field set, and one with each optional field empty,
   read back equal after the database is closed and opened again. Between them
   the cases cover all three schedules (with and without `time`), both due
   rules, all three assignee rules, a Create with and without `list_id`, and an
   Update.
2. In `InstanceChanges`, each field reads back equal as `KEEP`, as a value and,
   where the type allows it, as `None`. Priority 1 and `KEEP` stay apart, and so
   do an empty tuple of categories and `KEEP`.
3. A duration with days and seconds keeps them apart, and `on_completed` keeps
   its order.
4. A row written as literal JSON in the test reads as the expected template, so
   a change to the stored format fails a test.
5. `templates()` is ordered by id and empty in a new database. `template()`
   gives `None` for an unknown id.
6. `replace_template` changes only that template. `remove_template` removes it
   and returns it as it was. Both raise `NoSuchTemplate` for an unknown id and
   change nothing.
7. A database at version 2 with a member and a session opens, keeps both and
   can store a template.

### S2. Give the reactor its definitions and checkpoint

A single-row checkpoint table with its migration, blocking `Database` methods
to load and save it, and two classes in `calcify.db` that implement
`Definitions` and `Checkpoint` over a `Database`. They run it with
`asyncio.to_thread`, as `calcify.db` has no reason to import FastAPI. Nothing in
the app uses them until E3.5.

1. The checkpoint is `None` in a new database.
2. A saved time loads as the same instant, in UTC, after the database is opened
   again, also when it was given in another timezone. It is stored exactly:
   rounding down is the reactor's job (phase plan, 1.5).
3. A second save replaces the first, and the table holds one row. An earlier
   time also replaces a later one.
4. `Definitions.template` gives the template as it is stored at that moment, a
   replacement made since the last call included, and `None` for an unknown id.
   `Definitions.members` leaves out a removed member.
5. While another thread holds up the database call, the event loop still runs
   other work, for each of the four methods.
6. basedpyright accepts each class where its protocol is asked for.

### S3. Send templates on the event stream

`TemplateCatalog`, the `Context` field, the app and the `attached` fixture
building it, `template_change_event` in `api/wire.py`, `snapshot_event` taking
the templates, and the event stream reading a third set of changes. The routes
are still stubs, so the tests change templates through the catalog.

1. A new stream's `snapshot.templates` holds every stored template, in the
   shape of `wire_template`.
2. `add` sends `template.upserted`, `change` sends `template.upserted` with the
   whole new template, and `remove` sends `template.removed` with the template
   as it was. Every open stream gets each one once.
3. A catalog subscriber gets `TemplateAdded`, `TemplateUpdated` with the right
   `before` and `after`, and `TemplateDeleted`.
4. With the database read of a new subscription held up, a change made
   meanwhile arrives after the snapshot. With a change's database write held
   up, a stream opened meanwhile has it in the snapshot and gets no event for
   it.
5. Two changes to different fields of one template that run at the same time
   both survive.
6. A change that fails in the database, a function that raises, and an unknown
   id send nothing and leave the template as it was.
7. A subscriber that falls too far behind has its changes ended, and its
   stream's response ends.
8. Leaving a stream releases its template subscription. Without a live session
   nothing is subscribed.
9. The tests of member, list and task events, keep-alives and stopping pass
   unchanged, apart from set-up.

### S4. Create a template

`POST /templates`, `api/template_bodies.py` and the new refusals.

1. A body with every field gives 201 and the wire template with a UUID as id.
   Reading the database gives the same template, and an open stream gets one
   `template.upserted` equal to the response.
2. A body with only `summary` and `list_id` gets the defaults of
   `TemplateCreate`.
3. An action whose `template_id` is left out or `null` comes back, on the
   stream and from the database, with the new template's own id, for a Create
   and for an Update.
4. An Update that names only `assignee` comes back with only `assignee` in
   `changes`. One with `null` for `description`, `alarm` and `assignee` comes
   back with those as `null`. `null` for `priority` and `categories` comes back
   as 0 and `[]`.
5. 422, with nothing stored and no event, for: an unknown `list_id` on the
   template; and in an action, an unknown `list_id`, `template_id`, fixed
   member, rotation member, or assignee of an Update. Each is one case. A
   member who was removed counts as unknown.
6. A schedule that raises `InvalidSchedule` when it is built is 422, stores
   nothing and sends nothing. E3.3 may not have merged, so the test makes the
   constructor raise. E3.8 tests real patterns.
7. A blank title is 422 (this route's half of `calcify-ilu`). Without a session
   the answer is 401, also for a body with a wrong shape.
8. The `POST /templates` case leaves `tests/test_api_stubs.py`, and the README's
   Status paragraph says the route is implemented.

### S5. Change and delete a template

`PATCH` and `DELETE /templates/{id}`.

1. For each field of `TemplatePatch`, a body that names only it changes only
   it. The answer is 200 with the whole template, the database holds the same,
   and an open stream gets one `template.upserted` equal to it.
2. `null` clears `description` and `alarm`, makes `priority` 0 and `categories`
   empty. `{}` is 200 and changes nothing.
3. `"settings": {}` keeps a setting that is off.
4. An action whose `template_id` is left out, `null` or the template's own id
   comes back with the template's id.
5. Only the named fields are checked. With its list gone, or with an action
   that names a deleted template or a removed member, a template can still be
   renamed. Naming `on_completed` checks every action in it: one that names a
   deleted template is 422.
6. The 422 cases of S4 (each unknown id, and `InvalidSchedule`) hold for
   `PATCH`, change nothing and send nothing.
7. For an unknown template, a wrong shape is 422, and a well-formed body is 404
   even if it also names an unknown list or a schedule that is refused. A blank
   title is 422.
8. `DELETE` is 204, removes the template from the database and from the next
   snapshot, and sends one `template.removed` with the template as it was. A
   second `DELETE` is 404 and sends nothing.
9. Deleting a template that another one's action names is 204, and the other
   template is unchanged. A held task with the deleted template's id is
   unchanged.
10. Without a session both are 401.
11. Both cases leave `tests/test_api_stubs.py`, where only
    `POST /templates/{id}/instances` remains of the template routes. The
    README's Status paragraph is current.

## 4. The phase test

Its marker stays: E3.7 removes it. `uv run pytest phase_tests` must pass after
every story. If the phase test has merged by S5, run it once with `--runxfail`.
It should get through step 2 and stop at step 3, which starts a template. S5
owns an earlier stop that calcify causes.

## 5. Choices made here

- **An action that names something deleted must be fixed when the actions are
  edited.** A client that sends back a list of actions it read gets 422 if one
  of them names a deleted template or a removed member. That follows from
  phase plan 1.6, and renaming the template is not affected.
- **A `PATCH` that changes nothing still sends `template.upserted`**, as
  renaming a member does. The reactor writes nothing for it, because no field
  differs.
- **`settings` is merged; `schedule` and `on_completed` are replaced whole.** A
  schedule has no meaning in parts.
- **Snapshot templates are ordered by id.** The API promises no order.

After S5 merges, `calcify-ilu` can be closed: the contract story settled the
shapes, and S4 and S5 test the routes.
