# E4.4 JMAP push source: epic plan

Epic: `calcify-zul.1` (lane Storage). Date: 2026-12-31.

With `jmap_url` set, calcify holds Stalwart's JMAP event stream open and syncs
when it announces a change. The poll stays on, slow while all is well and quick
after a failure. Numbers in brackets are design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
[3, 8] and the [phase plan](README.md), whose 1.6 is the contract. The files in
`docs/decisions/phase-4/` bind it too. It is planned against `main` at
`e154b61`, which has the contract, the phase test, E4.1 and E4.3.

## 1. Stories

Each is stacked on the one before it.

| Key | Story | Track |
| --- | --- | --- |
| S1 | Count a waiting step's tries by time | full |
| S2 | Poll quickly while something is wrong | full |
| S3 | Read a JMAP event stream | full |
| S4 | Sync on JMAP announcements | full |
| S5 | Run the push source beside polling | full |

Until S5, nothing in the running app uses S2 to S4. S1 changes nothing while
passes are 30 seconds or more apart.

**Files.** Anything else a story needs is a finding for triage.

- S1: `src/calcify/reactor/steps.py`, `src/calcify/reactor/reactor.py`,
  `tests/reactor/`.
- S2: `src/calcify/sources/polling.py`, `src/calcify/state/local_copy.py`,
  `src/calcify/reactor/steps.py`, `src/calcify/reactor/reactor.py`; new
  `tests/support/virtual_time.py` and a test of it;
  `tests/sources/test_polling.py`, `tests/state/`, `tests/reactor/`.
- S3: new `src/calcify/sources/jmap_stream.py`; new tests in `tests/sources/`;
  `tests/support/stalwart.py` and `tests/support/jmap.py`.
- S4: new `src/calcify/sources/jmap_push.py`, `src/calcify/sources/__init__.py`;
  new tests in `tests/sources/`.
- S5: `src/calcify/app.py`, new `tests/test_app_sources.py`,
  `tests/test_startup.py`, `tests/support/calcify_process.py`; the marker of
  `test_jmap_push` in `phase_tests/test_phase_4.py`; the Configure section of
  `README.md`.

The reactor and `app.py` are agreed exceptions to lane ownership (phase plan,
section 3). E4.2 runs beside this epic. It edits `reactor/actions.py`,
`tests/reactor/test_template_edits.py`, its own phase test marker and the
README's Status paragraph, so this epic leaves those four alone.

The Stalwart end gates apply to every story but S1.

## 2. How it is built

**No test waits for real time to pass.** Intervals, waits and silence are tested
on an event loop whose clock is virtual: when nothing is ready to run, the time
jumps to the next timer. `tests/support/virtual_time.py` gives it as a loop
factory for `asyncio.run` (S2). The production code then uses plain
`asyncio.sleep`, `asyncio.timeout` and the loop's `time()`, and takes no clock
parameter. The loop is only for fakes in the same thread, because real sockets
and worker threads would not hold the clock back. If nothing is ready and no
timer is set, it raises instead of hanging. Tests against a real server may have
a timeout, but only to bound a failure.

**Counting tries (S1).** `Steps.retry` also takes the pass's `began`. Each
waiting step remembers its count and the `began` of the last pass that counted.

**Quick polling (S2).** `Polling` takes the interval and an optional function
that says whether to poll quickly. It waits in slices of at most 45 seconds.
After each slice it syncs if the whole interval has passed since its last sync
ended, or if the function says so. Three read-only facts feed that function,
which `calcify.app` puts together (S5):

- `State`: whether the last pass was complete. It is true after the load, false
  after a pass that was incomplete or raised, and does not change during a pass;
- `Reactor`: whether any step waits, a template edit's included;
- the push source: whether an open stream has proved healthy.

**The stream (S3)** knows HTTP and JMAP, and no timing rule but the limit on
opening. It is a context manager that opens one stream and gives its `state` and
`ping` events in order. Everything that goes wrong on the way is one exception
type, whose text is fit for the log.

**The source (S4)** knows the timing rules and nothing of HTTP. It is given a
function that opens a stream. One task reads streams and another syncs, so
reading goes on during a sync, and announcements that arrive meanwhile only set
a flag.

**What Stalwart does**, checked for this plan on 2026-12-31 against the v1.2.2
container:

| Check | Result |
| --- | --- |
| `GET /.well-known/jmap` | 307 to `/jmap/session`, a path without a host |
| `eventSourceUrl` | `https://<configured host>/jmap/eventsource/?types={types}&closeafter={closeafter}&ping={ping}` |
| The session resource without credentials | 200. So a wrong password need not show before the stream is opened |
| `ping=30` | An `event: ping` after 30, 60 and 90 seconds. None on opening |
| An announcement | `event: state` with a `StateChange` in `data`, at once |
| An app password | `x:AppPassword/set` on `/jmap` with `{"create": {"new": {"description": ...}}}`, sent as the account itself, returns the `secret` |

## 3. S1. Count a waiting step's tries by time

1. A failed try counts only if its pass is complete and began 30 seconds or
   more after the last pass that counted for that step. The first complete pass
   it fails at always counts. Exactly 30 seconds counts, and a moment less does
   not.
2. A step that fails at 50 complete passes within 30 seconds is tried at each,
   still waits, and has used one try.
3. With passes one second apart, a step that always fails is given up at the
   pass that begins 270 seconds after the first one that counted, not before.
   The error in the log still names the step and the number of tries.
4. With passes 30 seconds or more apart, a step is given up at its tenth
   complete pass, as today.
5. Each step has its own count: one that starts to wait in the middle of a burst
   is not given up along with an older one.
6. An incomplete pass never counts, and does not move the time that the next
   count is measured from.
7. Through the `Reactor`, the time is `SyncFinished.began` and not the reactor's
   clock: with that clock standing still, passes that began 30 seconds apart
   count.
8. The other tests of `tests/reactor/` keep what they check. Those that give up
   a step move `began` on between passes.

## 4. S2. Poll quickly while something is wrong

On the virtual clock, with an interval of 300 unless a criterion says otherwise:

1. Without the function, and with one that is never true, syncs start exactly
   300 seconds after the last one ended. The same holds for intervals of 1, 45,
   60 and 100 seconds.
2. While the function is true, syncs start 45 seconds after the last one ended.
   With an interval of 20 they stay at 20.
3. If the function turns true 100 seconds into a wait, the next sync starts no
   more than 45 seconds later. If it turns true and false again between two
   checks, nothing extra happens.
4. Once the function is false again, the next sync is 300 seconds after the last
   one ended.
5. A sync that raises is logged with its traceback and polling goes on.
   Cancelling ends the source, both while it waits and during a sync.
6. `tests/sources/test_polling.py` runs on the virtual clock and has no real
   sleeps.
7. The virtual loop has its own tests: an hour's sleep moves the loop's time by
   an hour; timers fire in order; a wait that nothing can end raises.
8. `State`'s property is true after the load and after a complete pass. It is
   false after a failed lookup, a failed load of a new list, a failed sync of
   one list, and a pass that raises. The next complete pass makes it true. While
   a pass runs it keeps its value. A write, refused or not, does not change it.
9. `Reactor`'s property is false at the start, and true while a step of a
   trigger, of an un-completing or of a template edit waits. It is false once
   the last one is done, dropped or given up.
10. `calcify.sources` imports neither `calcify.state` nor `calcify.reactor`.

## 5. S3. Read a JMAP event stream

Over a mock transport, or a small local server where the connection matters:

1. It reads the session resource at `jmap_url` and then opens the event stream,
   both with the CalDAV user name and password.
2. The stream is asked for with `types` naming exactly `Calendar` and
   `CalendarEvent`, `closeafter=no` and `ping=30`, wherever the template has
   those variables. Other text in the template stays, other braces included.
3. Every request goes to the scheme, host and port of `jmap_url`. An
   `eventSourceUrl` on another host is used for its path and query only, and so
   is the `Location` of a redirect. A test with a second server checks that it
   gets no request.
4. Redirects are followed at most 5 times. A loop of them is an error.
5. `state` and `ping` events come out in order. Comments, blank lines and events
   of other names do not. Events are read correctly when they arrive split
   across chunks, with CRLF line ends, and with or without a space after the
   colon.
6. An open stream has no read limit of its own: silence is left to S4.
7. Each of these raises the one exception type: a refused connection, a 401, a
   404 and a 500 on either request, a session that is not JSON or has no usable
   `eventSourceUrl`, an answer on the stream that is not `text/event-stream`, a
   connection that breaks in the middle of the stream, and a server that does
   not answer the opening within 30 seconds. A stream that the server ends
   cleanly just ends.
8. Neither the text of the exception nor the log holds the password or an
   `Authorization` value.
9. Leaving the context closes the connection, also on cancellation during the
   opening and while waiting for an event.
10. On Stalwart, with an app password made by a new helper in
    `tests/support/stalwart.py`: the stream opens at the `/.well-known/jmap`
    URL, and gives a `state` event for a task written over CalDAV with that same
    app password, and one for a new task list. With a wrong password it raises
    the exception type.

## 6. S4. Sync on JMAP announcements

On the virtual clock, with scripted streams, unless a criterion says otherwise:

1. It syncs once each time a stream opens, the first time included, and once for
   a `state` event. A `ping` causes no sync.
2. While a sync runs, any number of announcements lead to one more sync after
   it. A stream that ends and opens again during that sync adds none. No two
   syncs of the source overlap.
3. A change made while the stream was down is synced when it opens again, with
   no `state` event.
4. A stream is dead when neither a `ping` nor a `state` event has come for more
   than 60 seconds since the last one, or since it opened. It is then closed
   before another is opened. A ping every 30 seconds keeps it open for an hour.
   A sync that takes 10 minutes does not make a stream dead.
5. After a stream that ended, died or could not be opened, the waits are 1, 2,
   4, 8, 16, 32, 60, 60 seconds and so on. Each time the reason is logged as a
   warning without a traceback.
6. The wait goes back to 1 second only after a `ping` or `state` event 60
   seconds or more after the stream opened. Events at 59 seconds, an open stream
   without an event, and an opening alone do not reset it.
7. A server that accepts each stream and closes it at once, with and without a
   `state` event first: in the first ten minutes there are at most 15
   connections, and at most one sync for each opening and one for each event.
8. A server that refuses every stream is tried on the same waits, and causes no
   sync.
9. The healthy property is false before the first stream and until the event of
   criterion 6, true from then on, and false as soon as that stream ends or is
   dead. The next stream has to prove itself again.
10. A sync that raises is logged with its traceback, and the next announcement
    syncs again. An unexpected error from the opener or the stream is logged
    with its traceback and handled like any other end of the stream.
11. Cancelling ends the source while it waits to reconnect, while it opens,
    while it reads and during a sync. The stream is closed and no task is left.
12. On Stalwart, with an app password for both CalDAV and the stream, and with
    `State` over the real store and **no polling**: once the sync of the opening
    is over, a task written by another client reaches a subscriber of the state.
    So does a task written by a second account to a list that calcify's account
    shares with it.

`calcify.sources` exports the source and what S5 needs to build one from
`CalDavConfig`. `ChangeSource` does not change.

## 7. S5. Run the push source beside polling

`calcify.app` gets one function that builds the change sources from
`CalDavConfig`, the state and the reactor. Without `jmap_url` it gives `Polling`
alone, without a quick mode. With it, it gives `Polling` with the function of
section 2 and the push source. `_lifespan` runs what it gives. The reactor's and
the push source's failures stay apart: neither ends the other, or calcify.

On the virtual clock, with the function's real sources, a real `State` and
`Reactor`, a store in memory, the reactor fakes of `tests/reactor/helpers.py`
and scripted streams, with an interval of 300 and a stream that has proved
healthy:

1. While all is well, polls are 300 seconds apart.
2. A sync caused by an announcement fails once for one list. The change reaches
   a subscriber within 45 seconds with no further announcement, and polls are
   then 300 seconds apart again. The same holds when the pass raises.
3. A follow-up whose create fails once in a pass caused by an announcement is
   created within 45 seconds, once.
4. A template edit whose write fails once is written within 45 seconds.
5. A burst of more than 10 announced passes within 30 seconds, while the create
   of a follow-up fails, does not give the step up. Once the store recovers, the
   follow-up is created.
6. With a server that refuses every stream, polls are 45 seconds apart, or as
   configured if that is shorter. After the healthy stream ends, they are again
   at most 45 seconds apart.
7. Without `jmap_url`, polls are at the configured interval, also after a failed
   pass and while a step waits, and no stream is opened.

Against the test CalDAV server, with calcify as a process or its lifespan:

8. With a `jmap_url` where nothing listens, and with one that answers 404,
   calcify starts and serves, and a change by another client arrives by polling.
9. No task is left after the lifespan, and calcify stops within the usual limit
   while a stream is open (Stalwart only) and while the source waits to connect.
10. On Stalwart, `test_jmap_push` passes, and its `xfail` marker is gone. Its
    steps do not change. The marker of `test_postpone_skip_and_history` is E4.2's.

The README's Configure section:

11. It has `jmap_url` in the example and says that it is optional, that push is
    on when it is set, that `https://<host>/.well-known/jmap` is the usual
    value, and that the CalDAV user name and password are used, only on that
    URL's own host. It gives the defaults of `poll_interval_seconds`, 45 without
    push and 300 with it, and says that polling is quicker after a failure. It
    says that a change to a list that another account owns and shares with
    calcify's account is not announced and waits for the poll, so a household
    with such lists should keep the poll short. This one is checked by reading.

## 8. Choices made here

- **A redirect's host is ignored**, like that of `eventSourceUrl`. The phase
  plan sends the credentials only to the origin of `jmap_url`. A server whose
  well-known URL points to another host then fails, is logged, and needs its
  real session URL in the config.
- **Only `ping` and `state` count as signs of life.** Comments do not. A server
  that pings less than once a minute therefore counts as dead each time, and
  calcify polls every 45 seconds beside it.
- **Every `state` event leads to a sync**, whichever account it names. An
  extra pass is cheap, and a missed one waits for the poll.
- **A push sync does not put off the poll.** `Polling` counts from its own last
  sync, so it needs to know nothing of the other source.
- **A server clock that is set back** delays giving up, because S1 compares
  `began`. The step is still tried at every pass.
- **The virtual loop instead of a `sleep` parameter**, so that every timing rule
  is tested as it runs, with no test-only parameter in the sources.

## 9. Handed on

None of these blocks the epic.

- `calcify-0fv` adds `GET /status` and reworks `test_jmap_push` to see push
  instead of timing it. It uses the healthy property of S4 and adds whether a
  stream is open and what caused each sync. This epic adds neither, because
  nothing here would use them.
- Design section 11, risk 5 is updated by `calcify-3xr.4`.
