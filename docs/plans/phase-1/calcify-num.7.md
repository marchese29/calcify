# E1.7 Event stream: epic plan

Epic: `calcify-num.7`. Lane: Server. Date: 2026-12-29.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
and the [phase plan](README.md). It delivers `GET /events`: a snapshot on every
connect, then the `task.*` events, and a comment about every 20 seconds. The
event shapes and the table from change to event are in phase plan 1.3 and are
not repeated here. Numbers in brackets are design sections.

## 1. Stories

Two stories, stacked in this order.

| Key | Story | Track | Stacked on |
| --- | --- | --- | --- |
| S1 | Turn tasks and changes into stream events | Full | main |
| S2 | Serve the event stream | Full | S1 |

**Files.**

| Story | May touch |
| --- | --- |
| S1 | `src/calcify/api/`, `tests/` |
| S2 | `src/calcify/api/`, `tests/`, `README.md` |

Not `calcify.model`, `calcify.state`, `calcify.db`, `calcify.app`,
`phase_tests/` or `.github/`. There are no new dependencies. `calcify.api`
reaches the local copy only through `TaskFeed` in `calcify.model.ports`; only
tests import `calcify.state`.

**The phase test keeps failing as expected.** Nothing is attached to the app
until E1.8, so the test still stops at `GET /auth/login`, and the `xfail` marker
stays.

### S1. Turn tasks and changes into stream events

Pure functions in a new module of `calcify.api`. No route, no I/O.

- **Model to wire.** Convert the model's `Task`, `TaskList` and `Member` to the
  shapes in `api/schemas.py`. `GET /me` uses the same `Member` conversion, so
  there is one of each.
- **Snapshot.** Members, lists and open tasks give the `snapshot` event, with
  `templates` always `[]`.
- **Change to event.** A `TaskChange` gives one event or none, by the table in
  phase plan 1.3. The match over change types and statuses is exhaustive, so
  the type checker reports a new one that nobody handled.
- **Event to bytes.** One `event:` line, one `data:` line of JSON and a blank
  line. No `id:` or `retry:`. `fastapi.sse.format_sse_event` is public and does
  the framing.
- An event is a typed value (a name with its schema object), not a `dict`.

Acceptance criteria:

1. A model task with every field set, and one with only the required fields,
   convert to wire tasks with the same values. Every field of the wire `Task`
   is in the JSON, unset ones as `null`, `0` or `[]`.
2. In the JSON, an all-day due date is `2027-01-05`. A timed one keeps its
   offset, such as `2027-01-06T09:00:00-05:00`, and so does a timed one at
   midnight, which must not turn into a day. An alarm 4 hours before is `PT4H`.
   The ETag keeps its quotes.
3. A table test covers `TaskAdded` and `TaskDeleted` for each of the three
   statuses, and `TaskUpdated` for all nine pairs of status before and after.
   Each gives exactly the event in phase plan 1.3, or none. `task.upserted`
   carries the task as it is after the change, with its new ETag.
4. An update that changes only an open task's ETag gives `task.upserted`.
5. The snapshot event has exactly the keys `members`, `lists`, `templates` and
   `tasks`, with `templates` equal to `[]`. With no members, lists or tasks,
   each is `[]`.
6. The bytes of an event are exactly one `event:` line, one `data:` line and a
   blank line, also when a title and a description hold `\n`, `\r\n`, U+2028, an
   emoji and the text `data: x`. Splitting on `\n` and parsing the JSON gives
   the original text back.
7. `GET /me` answers as before.

### S2. Serve the event stream

- **`Context` gains two fields.** `feed: TaskFeed`, which E1.8 fills with the
  local copy, and `keep_alive_seconds: float = 20`, so tests can use a short
  interval without patching.
- **Order of a request.** Session check, then the members are read off the event
  loop, then the subscription is taken, then the response starts. A failure
  before the first byte is therefore an ordinary 401 or 500, not a broken
  stream.
- **The subscription is held for exactly as long as the response.** It is
  released when the client leaves, when the stream ends and when sending fails.
  A dependency with `yield` does this (section 2).
- **Then events.** The snapshot first, then each change in order. Changes that
  give no event send nothing.
- **When `changes` ends, the response ends normally.** The client reconnects and
  gets a fresh snapshot [7.1]. This holds whatever the reason, so E1.8 can end
  streams by ending subscriptions.
- **Every `keep_alive_seconds`, whether or not events were sent**, the stream
  checks that its session is still live. If so, it sends an SSE comment. If not,
  it ends. A steady flow of changes must not put this off.
- `Last-Event-ID` is ignored [7.1].
- Headers: `Content-Type: text/event-stream`, `Cache-Control: no-store`, and
  `X-Accel-Buffering: no`, so nginx doesn't hold events back.
- `/events` leaves `tests/test_api_stubs.py`. `README.md`'s status says the
  stream works but gets no data from `calcify.app` until E1.8.

The tests run the app under a real uvicorn server in the test's own event loop
and read the open response over a socket. Starlette's `TestClient` returns a
response only once it has ended, so it can't show any of this. Tasks come from
`load_state` over `InMemoryTaskStore`, driven by `put`, `delete` and
`state.sync()`. A small reader in `tests/support/` splits the stream on `\n`
only and keeps comments visible. `phase_tests/` isn't imported. Sign-in uses
`sign_in` and `session_cookie` from `tests/support/api.py`, as the E1.6
decisions require.

Acceptance criteria:

1. Without a cookie, or with a made-up, expired or ended session, `GET /events`
   answers 401 and never subscribes to the feed. Shown with a feed that records
   subscriptions.
2. With a session it answers 200 with the three headers above. The first event
   is a `snapshot` with every member in the database, every list and exactly the
   open tasks. Completed and cancelled tasks are left out.
3. With the stream open, one edit, one add, one completion, one cancellation and
   one deletion arrive as exactly two `task.upserted`, the edited one with its
   new ETag, and three `task.removed` with reasons `completed`, `skipped` and
   `deleted`. An edit to a completed task made in the same sync sends nothing.
4. No event has an `id:` line. A second connection, sent with a
   `Last-Event-ID` header, starts with a `snapshot` of the current state and
   nothing from before it.
5. Two open streams each get every change.
6. A change published after the subscription is taken and before the client has
   read the snapshot arrives once, after the snapshot.
7. On a quiet stream with a short `keep_alive_seconds`, at least three comments
   arrive, and a change after them is still delivered. `Context`'s default is
   20.
8. With changes arriving faster than `keep_alive_seconds`, comments still
   arrive between the events, and no event is lost, repeated or split.
9. After `POST /auth/logout`, that session's open stream ends by itself, on a
   quiet stream and on one with a steady flow of changes. A stream opened with
   the member's other session stays open. A session that expires while its
   stream is open ends it too, using the `clock` fixture.
10. When the feed ends `changes`, the client sees the response end cleanly,
    without a protocol error, and a new connection gets a fresh snapshot.
11. When the client disconnects from a quiet stream, the subscription is
    released without waiting for the next change or keep-alive. Shown with a
    long `keep_alive_seconds` and a feed that records when each subscription is
    left. It is also released in criteria 9 and 10.
12. If reading the members fails, the answer is 500 and no subscription is left
    open.
13. `from calcify.app import app` still works with `CALCIFY_CONFIG` unset, and
    `GET /events` without a cookie still answers 401 with nothing attached.

Timing tests assert order and that something happened within a generous limit,
never that it was fast.

## 2. What was checked for this plan

Throwaway runs on this box (aarch64, Python 3.15, FastAPI 0.165.0, Starlette
1.10.0, uvicorn 0.54.0), on 2026-12-29. The first three used `load_state` over
`InMemoryTaskStore`, with uvicorn in the same event loop as the client.

- The snapshot and a later change each reached an open `httpx2` stream as they
  were sent.
- A subscription held by a dependency with `yield` stays open while the response
  streams. It was released as soon as the client closed the connection, on a
  stream that was otherwise quiet.
- **An open stream blocks uvicorn's shutdown.** With one open, the server was
  still waiting 4 seconds after being told to stop, and finished once the client
  left. By its source, uvicorn waits for open connections before it runs the
  app's lifespan shutdown, with no time limit under the pinned start command.
- The wire `Task` built from a day stays a day, and an aware midnight stays a
  time with its offset. `model_dump_json` escapes newlines and leaves U+2028 as
  it is, so a reader that splits on every Unicode line break would cut an event.
- The wire `Priority` refuses anything outside 0 to 9. The codec already turns
  such a value into 0, so one odd task can't break everybody's snapshot.
- By its source, FastAPI's own event stream support (`response_class=
  EventSourceResponse` on a handler that yields) sends its comment after 15
  quiet seconds. The interval is a private constant.

## 3. Choices made here

- **A plain streaming response, not FastAPI's built-in event stream.** The
  interval there is private and isn't the 20 seconds asked for, and there is no
  place for the session check. Don't set `response_class=EventSourceResponse` on
  a handler that returns a response: FastAPI then treats the handler as a
  generator.
- **An open stream ends within one keep-alive interval of its session ending.**
  E1.6 left this open. Without a check, a signed-out browser would go on
  receiving the household's tasks for as long as it stayed connected. Checking
  on the keep-alive costs one small query per stream every 20 seconds. Ending it
  at once would need a registry of streams by session, for little gain.
- **A comment goes out on a fixed beat, not only after silence.** The design says
  about every 20 seconds, and one timer then serves both jobs.
- **Two stories, not three.** The keep-alive and the wait for changes are one
  loop, and splitting them would have the second PR rewrite the first.

## 4. For later epics

- **E1.8** passes `feed` when it builds `Context`.
- **E1.8** must end open streams when calcify is told to stop, and can't do it in
  the lifespan shutdown, which uvicorn reaches only after they have closed
  (section 2). Something has to act on the signal itself. A stream ends as soon
  as its `changes` does.
- **E2.3** adds `member.*` events. Members are read just before the subscription
  is taken, which is safe while nothing announces them. Once something does, a
  member added between the two would be missed, so the two must then be taken as
  one moment. Removing a member removes its sessions, so its open streams end
  within one interval.
- **E2.5 and E3.2** add `list.*` and `template.*` events to the module from S1.
- **A client that stops reading without disconnecting** holds its connection
  until the network gives up on it. Its queue is bounded by the feed, so it costs
  little memory, and no other stream waits for it.
