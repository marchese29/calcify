# E1.8 Startup wiring: epic plan

Epic: `calcify-num.8`. Lane: Server. Date: 2026-12-29.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
and the [phase plan](README.md). It joins the modules the other epics built:
load the config, run the first sync, serve, poll, and stop cleanly. The start
command and the import rule are in phase plan 1.4 and are not repeated here.
Numbers in brackets are design sections.

## 1. Stories

Two stories, stacked in this order.

| Key | Story | Track | Stacked on |
| --- | --- | --- | --- |
| S1 | Start calcify from its config file | Full | main |
| S2 | Stop cleanly while streams are open | Full | S1 |

**Files.**

| Story | May touch |
| --- | --- |
| S1 | `src/calcify/app.py`, `tests/`, `README.md`, and `phase_tests/test_phase_1.py` only to remove the `xfail` marker |
| S2 | `src/calcify/app.py`, `src/calcify/api/`, `tests/` |

Not `calcify.model`, `calcify.state`, `calcify.sources`, `calcify.store`,
`calcify.db`, `calcify.config` or `.github/`. There are no new dependencies.

**The phase test starts to pass in S1**, not S2, because it closes its streams
before it stops calcify. Its strict `xfail` marker therefore has to go in S1, or
CI is red. The phase plan allows that edit; nothing else in the file changes.

### S1. Start calcify from its config file

`calcify.app` gets a lifespan. Its steps, in order:

1. Read the path in `CALCIFY_CONFIG` and call `load_config`. If the variable is
   unset or empty, fail with an error that names it.
2. Open the database at `config.database`.
3. Open the store with `config.caldav` and `config.timezone`.
4. `load_state`. Uvicorn listens only once the lifespan has started, so nothing
   is served before the first full sync is done and no snapshot is partial.
5. Attach a `Context` with the database, `public_url`, `oidc` and the state as
   `feed`.
6. Run `Polling(config.caldav.poll_interval_seconds)` with `state.sync` as a
   task, then serve.

On the way out, in reverse: cancel the polling task and wait for it, close the
store, close the database. Whatever was opened is also closed when a later step
fails.

Any failure in steps 1 to 5 fails startup. There is no retry (section 3).

`README.md`: the status no longer says that nothing is attached. It gains a
sample config, says that the dev server and `uv run calcify` need
`CALCIFY_CONFIG`, and that `public_url` must match the address used. It no longer
says the phase test is expected to fail, in "Develop" or in "Phase gate".

Tests that need a running calcify start it as a subprocess with the command in
phase plan 1.4, using `running_process`, `answers` and `free_port` from
`tests/support/process.py`, against the `caldav_server` fixture. `tests/` doesn't
import `phase_tests/`.

Acceptance criteria:

1. `uv run pytest phase_tests` passes with the `xfail` marker removed and no
   other change to the test.
2. With `CALCIFY_CONFIG` unset, empty, naming a missing file, or naming a file
   with an unknown key, the process exits with a non-zero status without ever
   answering a request. Its output names the variable in the first two cases, and
   the path and the problem in the others.
3. The process also exits non-zero, without answering a request, when the CalDAV
   server refuses connections, when it refuses the password, and when the
   database's directory doesn't exist.
4. In the criterion 3 cases, the output holds neither the CalDAV password nor the
   OIDC client secret.
5. While the CalDAV server holds back an answer to the first sync, connections to
   calcify's port are refused. Once the answer is released calcify serves, and
   the first `snapshot` holds every open task.
6. A task added on the CalDAV server while calcify runs reaches a new
   connection's snapshot, with `poll_interval_seconds = 1`. If the CalDAV server
   was unreachable for a poll in between, calcify is still serving and still
   picks the task up after the server is back.
7. After the lifespan ends, the CalDAV server gets no more requests and the
   database is closed: using it raises. The database is also closed when the
   first sync fails.
8. `from calcify.app import app` with `CALCIFY_CONFIG` unset still works, opens
   no file and makes no request, and the existing route tests pass without
   running the lifespan.

### S2. Stop cleanly while streams are open

After S1, telling calcify to stop while a browser has `GET /events` open hangs:
uvicorn waits for open responses with no time limit, and reaches the lifespan's
shutdown only after they end (section 2). Something has to act on the signal.

- **On SIGTERM or SIGINT, calcify marks itself as stopping, and passes the signal
  on to the handler that was there before**, which is uvicorn's. Uvicorn still
  decides how the process stops, so a second Ctrl+C still forces it.
- The handlers go in as the lifespan starts, before the first sync, and the
  previous ones are put back when it ends, also after a failed startup.
- A signal handler may interrupt any code, so it only passes the news to the
  event loop (`call_soon_threadsafe`). The loop does the rest.
- **`Context` gains the stopping mark**, with a default that never stops, so
  existing tests build a `Context` as before. A stream that sees it ends its
  response normally, as when `changes` ends. The mark stays set, so a request
  that arrives on an open connection after the signal ends too.
- What a stream still had queued may be dropped. The client reconnects to a
  fresh snapshot [7.1].
- **A stop during the first sync abandons it.** Otherwise a CalDAV server that
  doesn't answer holds the process for the 30 second request timeout, or for
  several. The sync is cancelled, the store and database are closed, and startup
  fails.
- Python only allows signal handlers in the main thread. Run anywhere else, as
  under Starlette's `TestClient`, the lifespan skips them and works otherwise.

Acceptance criteria. "Stops" means the process ends by itself within a generous
limit that is well under the 30 second request timeout.

1. With two quiet streams open, calcify stops on SIGTERM, and on SIGINT. Each
   client sees its response end without a protocol error. The output holds
   uvicorn's "Application shutdown complete" and no traceback.
2. The same with changes arriving on the streams all the time.
3. The stream ends without waiting for the next keep-alive. Shown with a long
   `keep_alive_seconds`.
4. A stream opened once the mark is set ends by itself. It may send its snapshot
   first.
5. When the CalDAV server accepts connections and never answers, SIGTERM during
   the first sync stops calcify with a non-zero status, and it has served
   nothing.
6. SIGTERM while a poll is waiting on such a server also stops calcify, without a
   traceback.
7. After the lifespan ends, normally or by failing, the handlers for both signals
   are the ones from before it. While it runs, the earlier handler is called once
   for each signal.
8. The lifespan starts and ends normally outside the main thread.
9. The keep-alive, session and disconnect tests from E1.7 pass unchanged.

## 2. What was checked for this plan

A throwaway version of both stories on this box (aarch64, Python 3.15.3, uvicorn
0.54.0 with uvloop 0.23.0), on 2026-12-29, against Radicale.

- **The phase test passes with S1's wiring alone**: `--runxfail`, 22 seconds.
- **Without S2**, with one stream open, calcify was still running 8 seconds after
  SIGTERM and after SIGINT, logging "Waiting for connections to close".
- **With S2's approach**, SIGTERM and SIGINT ended the process in under a second,
  with a clean end to the response and an orderly lifespan shutdown.
- Uvicorn installs its handlers before the lifespan starts, so the lifespan can
  wrap them. After a graceful stop it raises the signal again, so the status
  after SIGTERM is "killed by SIGTERM", not 0. Tests must not expect 0.
- With a CalDAV server that accepts and never answers, SIGTERM during the first
  sync did nothing for the 8 seconds watched. Racing the sync against the mark
  ended it in under a second, with status 3.
- An unset `CALCIFY_CONFIG`, an unknown key and an unreachable CalDAV server each
  gave status 3. A bare `os.environ[...]` gives only `KeyError`, hence the error
  that names the variable.
- A failed startup logs a traceback. For an unreachable CalDAV server it is long,
  but its last line is the `StoreError`.
- If the port is taken, uvicorn runs the lifespan's shutdown and exits with
  status 3, so that case needs nothing here.

## 3. Choices made here

- **An unreachable CalDAV server at startup ends the process.** Phase plan 1.4
  says a failed startup exits non-zero, and E1.4 names the `StoreError` as one.
  Retrying is left to whatever runs calcify, which already restarts it. Once
  calcify has started, an outage only delays changes.
- **Uvicorn's access log stays as it is.** E1.6 left this here. It prints the
  callback's `code` and `state`. The code works once and can't be redeemed
  without the PKCE verifier and the client secret, which are not in that log.
  Removing it would mean editing uvicorn's log records from calcify, for no real
  gain. An operator can pass `--no-access-log`.
- **Streams are told to stop through `Context`, not by ending subscriptions.**
  E1.7 suggested the latter, but `Subscription` has no way to end one from
  outside, and adding it would change the contract and the Storage lane's code.
- **No time limit on a stop.** A client that has stopped reading with a full
  connection can still hold uvicorn up. The start command is pinned without
  `--timeout-graceful-shutdown`, and process managers kill after a wait. SQLite
  and the CalDAV server both survive that.
- **Two stories, not one.** The wiring is what the phase needs, and the signal
  handling is the part to argue about. S1 alone is usable: a stop with a browser
  open needs a second Ctrl+C or a kill.

## 4. For later epics

- **E2.1** writes to CalDAV. A stop lets requests in progress finish before the
  store closes, because uvicorn waits for them.
- **E3.4** runs the reactor as a second long-lived task. It starts after
  `load_state` and stops before the store closes, as polling does.
- **E5.1** replaces `Polling` where the lifespan builds it.
