# E1.3 CalDAV store and sync: epic plan

Epic: `calcify-num.3` (lane Storage). Date: 2026-12-29.

`calcify.store` is the only module that talks to CalDAV [8]. It finds the
account's task lists, loads every task in one, and then fetches only what
changed. This epic also writes the config loader. Numbers in brackets are
design sections.

This plan ranks below the [design](../../design/2026-11-21-caldav-storage.md)
and the [phase plan](README.md). The contract it implements, `TaskStore`, is in
phase plan 1.2 and isn't repeated here.

## 1. Stories

Four stories, stacked in this order.

| Key | Story | Track | Stacked on |
| --- | --- | --- | --- |
| S1 | Load the config file | full | main |
| S2 | Find the account's task lists | full | S1 |
| S3 | Load every task in a list | full | S2 |
| S4 | Sync only what changed | full | S3 |

**Files.**

| Story | May touch |
| --- | --- |
| S1 | `src/calcify/config.py`, `tests/test_config.py` |
| S2 to S4 | `src/calcify/store/`, `tests/store/` |
| S2 also | `pyproject.toml` and `uv.lock`, for `caldav` |
| S3 also | `src/calcify/codec/` and `tests/codec/`, for `NoTask` only (section 4) |

Nothing here touches `calcify.app`, `calcify.model` or `tests/support/`. The
Server lane may change `pyproject.toml` and `uv.lock` at the same time. On a
conflict, keep both dependency entries and regenerate the lock with `uv lock`;
never merge `uv.lock` by hand.

## 2. Interfaces

```python
# calcify.config: only calcify.app imports it, from E1.8 on
def load_config(path: Path) -> Config: ...


class ConfigError(Exception): ...


# calcify.store: exports exactly this
def open_store(config: CalDavConfig, timezone: ZoneInfo) -> AbstractAsyncContextManager[TaskStore]: ...
```

- `load_config` takes a path. Reading `CALCIFY_CONFIG`, and deciding what to do
  when it isn't set, is E1.8's job.
- `open_store` owns the HTTP client and closes it on exit. Entering it sends no
  request, so an unreachable server shows up as a `StoreError` from the first
  call. Until S4, its return type is the concrete class, because the class has
  no `sync` yet. S4 changes it to `TaskStore`.

## 3. Config file (S1)

The keys and defaults are in phase plan 1.4. Rules it leaves open:

- Every problem is a `ConfigError` that names the file, and the key where there
  is one (`caldav.url`). The message, and anything chained to it, never
  contains the value of a password or client secret. Pydantic's errors quote
  the input by default, and `tomllib` errors don't.
- Types are strict: `"45"`, `45.0` and `true` are not a poll interval.
- `public_url`, `caldav.url` and `oidc.issuer` are `http` or `https` URLs with a
  host. `public_url` loses any trailing slash, because the redirect URI is that
  value plus `/auth/oidc/callback`. The other two are kept as written: an
  issuer must match exactly.
- `timezone` must be a zone `zoneinfo` knows.
- Values that can't work are refused: an empty `database`, `username`,
  `password`, `client_id` or `client_secret`; a URL with spaces or other
  whitespace, or with a port that isn't a number from 1 to 65535; and a
  `public_url` with a query or fragment.
- `database` is kept as written, and isn't opened or created.

## 4. Talking to the server (S2 to S4)

Section 6 has what each rule is based on.

**Which python-caldav API.** Three request methods of `AsyncDAVClient`:
`propfind`, `sync_collection` and `report`. The library builds these requests,
negotiates authentication and follows redirects. The store reads the answers
itself, by parsing the response's public `raw` text with the standard library's
`ElementTree`. That passes strict basedpyright; the response's `tree` is an
untyped `lxml` element and doesn't. Not used:

- **`parse_propfind`, `parse_sync_collection`, `parse_calendar_query`,
  `results` and `get_calendars`.** They change hrefs (see Hrefs), so the store
  would ask for files and lists that don't exist. `get_calendars` also hides
  failed requests: if the principal request fails, it tries the account's URL
  instead.
- **`Calendar`'s methods.** They return "a value or a coroutine", which needs a
  cast on every call. `get_objects_by_sync_token` by default turns any error
  into a full download with a made-up token, `multiget` doesn't separate
  "deleted" from "not answered", and `get_todos` leaves out completed tasks.

The client gets `enable_rfc6764=False`, since the config gives a URL.

**One place for requests.** One function in `calcify.store` sends every request,
the discovery ones included. It checks and parses the answer, and returns its
`response` entries (original href, matching key, status, properties) and its
sync token. Nothing else in the store calls the client. It raises `StoreError`,
with any cause chained, when:

- the request fails or times out, or the body can't be parsed. python-caldav
  lets several unrelated types through: its own `DAVError`, `niquests` errors
  for connections and timeouts, and `lxml` errors for bad XML
- the status isn't 207, or the root element isn't `DAV:multistatus`. An HTML
  login page with status 200 would otherwise read as "no lists", "no changes"
  or "no objects", and empty the local copy

When the server did answer, the error carries the HTTP status, because `sync`
needs it to recognize a refused token (below). A private subclass of
`StoreError` is enough. python-caldav raises for a 401, 403 or 429, with the
status on its exception, and returns other failures as ordinary responses. Both
must end up as the same error.

An answer whose body isn't well-formed XML is a second private subclass,
because loading a list handles it (Garbled text, below). `except SyntaxError`
separates it from connection failures without importing `lxml`: the library's
`XMLSyntaxError` and `ElementTree`'s `ParseError` are both subclasses of it. The
library gives no HTTP status in that case, so this error has none.

Decoding tasks and keeping records happen outside this function, so a bug there
still surfaces as one.

**Timeout.** 30 seconds, as the module constant
`calcify.store.client.REQUEST_TIMEOUT`. python-caldav has none by default. The
constant is read when `open_store` is entered, and it is the one name in the
store, besides `open_store`, that a test may touch, with
`monkeypatch.setattr`. It applies to each HTTP request. Before authentication is
settled, the library answers a failed request with a probing `GET`, so a server
that never answers can take 60 seconds to fail on the first call.

**Hrefs.** Each entry keeps two forms:

- **The original**, exactly as the server wrote it. This is what goes into a
  multiget, XML-escaped and otherwise unchanged. A list's URL is its original
  href joined to the URL that was asked (`redirected_to` if the library followed
  a redirect).
- **The key**, which is the path decoded once with `urllib.parse.unquote`. It is
  used only for matching: a sync report to a multiget, an entry to the UID map,
  and an entry to the list itself. Servers may spell the same href `%40` in one
  answer and `@` in the next.

A key is never turned back into an href, because that can't be done reliably.
`sl%2Fash.ics` decodes to a path with one more segment. The library's own
decoding also rewrites `%2540` to `%40` first, so `bob%2540home.ics` becomes
`bob@home.ics`, which is a different file.

**Lists.**

- Discovery is three requests: `current-user-principal` from the configured
  URL, `calendar-home-set` from the principal, and a depth 1 `PROPFIND` of the
  home for `resourcetype`, `displayname` and
  `supported-calendar-component-set`. If the principal or the home isn't given,
  that is a `StoreError` saying which. A home that names no calendars is an
  account with no lists.
- A list can hold tasks if its `supported-calendar-component-set` has `VTODO`,
  or if it doesn't have that property, which means everything is allowed.
- The id is the last segment of the original href, decoded after splitting.
- The name is the display name, or the id if there is none.
- An `exclude_lists` entry that matches nothing on the account is logged as a
  warning. A typo there would otherwise sync a list that was meant to be left
  alone. The warning names the entry.
- `load` and `sync` need a list's URL, which discovery gives. For an id the
  store hasn't seen, they run discovery once. An id that still isn't there, or
  is excluded, or can't hold tasks, is a `StoreError`. This matters because
  Stalwart answers a sync of a list that doesn't exist with an empty success.

**Loading a list.** A `sync-collection` report with an empty token gives the
hrefs and the new token. Then `calendar-multiget` reports of at most 100 hrefs
each give the ETags and text, and `codec.decode` reads each one.

- A report can come in pages. Follow the token until a page isn't truncated.
  Where a page contradicts an earlier one, the later page is right. A truncated
  page without a new token is a `StoreError`: part of a list must never pass
  for all of it. The truncation marker is an entry with status 507.
- The report may name the list itself, which is dropped before the multiget
  (asking Stalwart for it fails the whole request), and objects already
  deleted, which are ignored.
- Every href asked for must be answered. A 404 means it was deleted in the
  meantime, and it is treated as deleted. That is safe only because the request
  used the server's own href. One with no answer at all, one with any other
  failing status, or an answer without text or an ETag, is a `StoreError`.
- A change made between the two requests is harmless: it is reported again by
  the next sync.

**Garbled text.** A task whose text holds a character XML doesn't allow, such as
a vertical tab pasted into a title, makes the whole multiget answer unparseable,
every time. It must cost only itself [phase plan 1.2]. `load` and `sync` share
one function for this:

- When a multiget's answer isn't well-formed XML, ask again for each half of its
  hrefs, one request after another, and so on down to single hrefs.
- When the answer for a single href isn't well-formed, send one check: the same
  multiget for that href, asking for the ETag and not the text. If the check
  succeeds, the text is the problem. The object is logged and left out like any
  other unreadable one. If the check says 404, the object was deleted.
- If the check fails in any way, the server is what's broken, and the call is a
  `StoreError`. So a server that sends malformed XML for everything fails the
  call instead of emptying the list, and does so at the first single href: 8
  requests for a batch of 100.
- Only malformed XML is split. A connection failure, a timeout, another status
  or a well-formed page that isn't a multistatus is a `StoreError` at once. So
  is malformed XML from discovery or from a sync report, which hold no task
  text.

One bad object in a batch of 100 costs about 13 extra requests on a full load,
and one (the check) when it is the only change in a sync. After that it costs
nothing until it changes again, since the report no longer names it.

**What isn't a task.** A list that also holds events gives objects without a
VTODO. Those are skipped without a warning, or a mixed calendar would log one
line per event. To tell them apart without the store knowing the format [8], S3
adds `NoTask`, a subclass of `UnreadableTask`, raised by `codec.decode` when the
text parses but has no VTODO. Any other `UnreadableTask` is logged as a warning
with the list id, href and reason.

**State.** For each list the store holds one record: the token it issued, the
server's token that stands behind it, and the UID of every task it returned, by
the href's key. A call replaces the record in one step, after everything it
needed has succeeded. A failed or cancelled call changes nothing.

**Tokens.** The `SyncToken` a caller gets is the store's own: a new random value
(`secrets.token_hex`) from every successful `load` and `sync`, including a
`sync` that found nothing. The server's token never leaves the store. Server
tokens can't say who issued them: both servers give the same string to two
clients that read the same list, and to two different empty lists. A counter
would have the same flaw between two stores.

**Syncing (S4).**

- `sync` with any token but the one in that list's record does a full load. That
  covers another instance's tokens, another list's, made-up ones and older ones.
  The contract allows a `FullSync` at any time, and holding only the latest
  token keeps memory bounded. Otherwise the report is sent with the server's
  token from the record.
- `removed` is every UID the record held before that no href holds afterwards.
  This one rule covers a deleted object, one that moved to another file name
  with the same UID (not removed), one replaced at the same href by a different
  UID (the old UID is removed), and one that can no longer be read (removed, as
  a full load would leave it out).
- The server refuses its token if it answers the report with
  `valid-sync-token`, or with any 4xx status other than 401 and 429. Then `sync`
  does a full load. If the real cause was something else, such as a 403 for
  lost access, the full load fails too and gives the `StoreError`.
- Any other failure is a `StoreError`, not a reason to download everything.

## 5. Acceptance criteria

Tests of the store use the `caldav_server` fixture and pass unchanged with
`--caldav-server=stalwart`; the implementer of S2, S3 and S4 runs
`uv run pytest tests/store --caldav-server=stalwart` and puts the result in the
PR. Lists and tasks are written over plain HTTP with
`tests/support/caldav_client.py`. Answers a real server won't give on request
(marked *scripted*) come from a small HTTP stand-in in `tests/support/`, or a
proxy there that changes one answer of the real server. Tests use `open_store`
and the `TaskStore` methods only. The one exception is `REQUEST_TIMEOUT`
(section 4), which a test may shorten.

File names below are written as they appear in the URL of the `PUT`, so
`bob%2540home.ics` is a file whose name contains the three characters `%40`.

### S1. Load the config file

1. A file with every key gives exactly the expected `Config`. One without
   `exclude_lists` and `poll_interval_seconds` gives an empty tuple and 45.
2. Leaving out any one required key or section raises `ConfigError` naming it.
3. An unknown key at the top level, in `[caldav]` and in `[oidc]`, and an
   unknown section, each raise `ConfigError` naming it.
4. `poll_interval_seconds` accepts 1 and refuses 0, `1.5`, `"45"` and `true`. A
   number for `password` and a string for `exclude_lists` are refused.
5. An unknown timezone, and a `public_url`, `caldav.url` or `oidc.issuer` that
   is empty, has no host or has another scheme, are refused by name.
6. `public_url = "https://calcify.example/"` loads without the slash.
   `caldav.url` and `oidc.issuer` keep theirs.
7. A missing file, a directory, text that isn't TOML and bytes that aren't UTF-8
   each raise `ConfigError` naming the path.
8. For a password and a client secret of the wrong type, and for a valid
   password beside an error elsewhere, the formatted traceback of the
   `ConfigError` contains neither secret.
9. Loading doesn't create the database file.

### S2. Find the account's task lists

1. An account with two task lists, one list that takes tasks and events, and one
   calendar for events only gives the first three, with their ids and display
   names. An account with nothing gives no lists.
2. A list whose URL segment has a space, `%`, `@` and a non-ASCII letter gets the
   decoded segment as its id, and excluding it by that id works. A list at
   `li%2540st/` gets the id `li%40st`.
3. An excluded list is left out. An `exclude_lists` entry that matches nothing
   logs a warning naming it, and the other lists are still returned.
4. *Scripted:* a list without `supported-calendar-component-set` is included,
   and a list without a display name is named by its id.
5. A wrong password and a server that isn't listening each raise `StoreError`.
   The password is in no `StoreError` message.
6. *Scripted:* for each of the three discovery requests in turn, with the other
   two answered correctly, `lists` raises `StoreError` when that one answers
   with a 500, with malformed XML, or with an HTML page and status 200. The HTML
   is well-formed XML, so that parsing it isn't what fails. An answer without
   the principal, or without the home, also raises `StoreError`.
7. *Scripted:* a server that accepts the connection and never answers raises
   `StoreError`. The test sets `REQUEST_TIMEOUT` to a second or less. Another
   assertion pins its normal value, 30.
8. Entering `open_store` succeeds with no server listening. After it exits, no
   connection to the server stays open.
9. `lists` called again after a failure, with the server back, returns the
   lists.

### S3. Load every task in a list

1. `load` returns every task in the list, completed and cancelled ones too, and
   nothing from other lists. Fields match what was stored, the three
   `X-CALCIFY-*` values and a floating time read in the configured timezone
   included. Each ETag equals the `ETag` header of a `GET`, quotes included.
2. An empty list gives an empty `FullSync` with a token.
3. Tasks stored under file names with a space, `%`, `&`, `@` and a non-ASCII
   letter are all loaded, as are the tasks of both lists in S2 criterion 2.
   `bob%2540home.ics` is loaded when it is alone in a list, and both tasks are
   when `bob@home.ics` is beside it. *Scripted:* a file the server lists as
   `sl%2Fash.ics` is asked for by that exact href and loaded (Radicale refuses
   to store one).
4. A list of 150 tasks loads completely.
5. One unreadable object leaves the others loaded and logs one warning with the
   list id and its href. `PRIORITY:high` is stored by both servers and can't be
   read today.
6. An event in a list that takes both is left out and logs no warning.
   `codec.decode` raises `NoTask` for text with no VTODO, and a plain
   `UnreadableTask` for text that isn't iCalendar.
7. *Scripted:* a report in two pages loads the tasks of both. An object listed
   in the first page and deleted in the second is left out.
8. *Scripted:* an object that answers 404 to the multiget is left out without
   an error.
9. *Scripted:* each of these raises `StoreError`: a truncated report without a
   new token, a report without a token, a multiget that leaves out an href, one
   that gives an object without an ETag, an HTML page with status 200 for
   either request, and a 500 for the second of two multigets.
10. `load` works on a store whose `lists` was never called. An unknown id, an
    excluded list and an events-only calendar raise `StoreError`.
11. With U+FFFF in the summaries of two tasks in a list of five, `load` returns
    the other three, and logs one warning for each of the two with the list id
    and its href. A list whose only task is such a one gives an empty
    `FullSync`. (Both servers store U+FFFF and send it back raw. Other control
    characters do this on Stalwart only; Radicale strips them.)
12. *Scripted:* a server that answers every multiget with malformed XML makes
    `load` raise `StoreError`, for a list of one task and for a list of five. A
    connection dropped during a multiget also raises it. After a 500 to a
    multiget, `load` raises `StoreError` and sends no further multiget.

### S4. Sync only what changed

1. `open_store` is annotated as giving a `TaskStore`, and passes basedpyright
   without a cast or an ignore.
2. With nothing changed, `sync` gives a `DeltaSync` with nothing in it, and its
   token works for the next `sync`.
3. After one add, one edit and one delete, `sync` gives a `DeltaSync` with
   exactly the first two in `upserted`, with their new ETags, and the third's
   UID in `removed`. The deleted task's file name differs from its UID. Syncing
   again with the new token gives nothing.
4. A delete is reported when the task was first seen by `load`, and when it was
   first seen by an earlier `sync`. With `bob%2540home.ics` and `bob@home.ics`
   in one list, deleting the first puts only its UID in `removed`, and then
   deleting the second puts only the other's.
5. Between two syncs: a task deleted and stored again under another file name
   with the same UID is only in `upserted`; an object replaced at the same URL
   by a task with another UID gives the new task in `upserted` and the old UID
   in `removed`; a task added and deleted is in neither.
6. A task edited into something unreadable is in `removed` and logs a warning.
   Once repaired it is in `upserted`. This holds for `PRIORITY:high` and for
   U+FFFF in the summary. In the second case another task edited before the same
   sync is in `upserted`, and the sync after it is an empty `DeltaSync`.
7. An added, edited or deleted event in a list that takes both gives an empty
   `DeltaSync` and no warning.
8. `sync` gives a complete `FullSync` for a token from another store that loaded
   the same unchanged list, one from another list when both lists are empty, a
   made-up one, and one older than the latest even if nothing changed between
   them. The token in it then gives a `DeltaSync`.
9. *Scripted:* when the server refuses its own token, with 403 and
   `valid-sync-token` and with a bare 400, `sync` gives a `FullSync` of what is
   there now. When it answers 500, 429 or 401, `sync` raises `StoreError` and no
   full load is requested.
10. *Scripted:* when the report succeeds and the multiget after it fails, `sync`
    raises `StoreError`. The next `sync` with the same token gives a `DeltaSync`
    with every change, removals included.
11. A sync of an unchanged list sends one request, and one with a single edit
    sends two. When that edit puts U+FFFF in the summary it sends three (the
    report, the multiget and the check), and the sync after it sends one.
    *Scripted* with a counting proxy, on a store that has already loaded the
    list.

## 6. What was checked for this plan

Throwaway runs on this box (aarch64, Python 3.15) on 2026-12-29, with
`caldav` 3.7.0 and `icalendar` 7.3.3 against Radicale 3.9.4 and Stalwart 1.2.2.

| Check | Radicale | Stalwart |
| --- | --- | --- |
| Discovery from the account's `url`, names and component sets | Works | Works |
| Files `bob%2540home.ics` and `bob@home.ics` together, and names with a space, `%`, `&`, `#`, `;` and `é`: listed, fetched by the original href, and matched by key again when deleted | Works | Works, also for `?`, `:` and `%2F`, which Radicale refuses to store |
| The list `li%2540st/`, found and synced through its original href | Works | Works |
| The same list through `get_calendars` | Wrong URL, `li@st/` | Same |
| A made-up token | 403 with `valid-sync-token` | Full listing, no error |
| The report names the list itself | No | Yes, for an empty or made-up token. A multiget that includes it fails with 403 |
| Sync of a list that doesn't exist | 404 | Empty success |
| Initial report on more than 2,000 tasks | Not run | 2,000, marked truncated; following the token gave the rest |
| `calendar-query` and a depth 1 `PROPFIND` on more than 2,000 | Not run | Refused with 507, which rules out both for loading |
| Multiget of 500, and of 2,104 | Not run | 500 works, 2,104 is refused with 507 |
| Same UID moved to a new file name | Old href deleted, new one changed | Same |
| Different UID at the same href | Changed only, no deletion | Same |
| An event stored in a tasks-only list | Accepted | Refused with 403 |
| `PRIORITY:high` stored | Accepted | Accepted |
| `DUE:bogus` stored | Refused with 400 | Accepted |
| U+FFFF or U+FFFE in a summary | Stored, and the multiget isn't well-formed XML | Same |
| U+0000, U+000B or U+001B in a summary | Stripped, reads fine | Stored, and the multiget isn't well-formed XML |
| U+007F, U+0085 or `]]>` in a summary | Reads fine | Reads fine |
| Splitting a batch of 100 with one such task | The other 99, in 14 requests: the first, 12 for the halves and the check | Same |
| Tokens of two different empty lists | The same string | The same string |

- A wrong password raised `AuthorizationError`, a closed port a `niquests`
  error, and malformed XML an `lxml` error. A 200 HTML page raised nothing and
  read as empty in all three of the library's parsers. The check in section 4
  refuses it.
- With the timeout set to 1 second, a server that never answers failed after 2,
  because of the probing `GET`.
- A prototype of section 4 (the one request function, discovery, report and
  multiget) passes strict basedpyright with no casts or ignores, and ran the
  href checks above on both servers. The same code reading `tree` gave 32 type
  errors.
- The splitting in section 4 was run too. Against a stand-in that sends malformed
  XML for everything it gave up after 8 requests, and against a closed port
  after one. Malformed XML raised `lxml`'s `XMLSyntaxError` from inside the
  library, also for a 500, so no response or status reaches the store.
- Stalwart limits requests per minute and at one time. Tests that write many
  tasks should do it one after another.

## 7. Risks and notes for later epics

- **A token whose history Stalwart has lost.** python-caldav's notes on servers
  say Stalwart answers one with a partial report and no error. The store can't
  see this, so a task deleted in that gap would stay in the local copy until
  calcify restarts. E0.1 (`calcify-3xr.1`) already checks what happens when a
  token expires. If it confirms this, the fix is an occasional full load, which
  belongs to E1.4's polling and needs a rule there.
- **Truncated initial reports on other Stalwart versions.** The same notes say
  the follow-up token skips the rest of the list. On 1.2.2 it didn't. E0.1
  should check the household's version with a list over 2,000 tasks, a size that
  completed tasks will reach in time.
- **A server that garbles only task text.** If every answer with text is
  malformed but the check succeeds, every task counts as unreadable, and the
  list reads as empty with a warning for each. That can't be told apart from a
  list whose tasks are all bad. Neither test server does it.
- **E1.4** has to pass the token from the latest result of each list. Every
  result has a new one, even when nothing changed, and the previous one gives a
  `FullSync`.
- **E1.4** can call `sync` for different lists at the same time. For one list it
  should wait for each call before the next; overlapping calls are safe but can
  give a needless `FullSync`.
- **E1.4** should expect a `FullSync` from any `sync`, and drop what isn't in it.
- **E1.8** reads `CALCIFY_CONFIG`, calls `load_config`, and keeps `open_store`
  open for the life of the app.
- **E2.1** adds writes here. It needs the original href for a UID, so the record
  will have to keep that beside the key, and the original text (E1.2 plan,
  section 8).
- **E2.5** handles lists that appear or go away. Until then a deleted list
  gives a `StoreError` on Radicale and no changes on Stalwart.

## 8. Choices made here

- **Discovery on demand.** `load` and `sync` don't require `lists` to be called
  first, because `TaskStore` doesn't say so and the in-memory fake doesn't
  either.
- **The store reads the server's XML itself.** The design picks python-caldav so
  that calcify doesn't have to solve discovery and server quirks again [9]. The
  library still does the requests, authentication and redirects, but its parsers
  lose the original href, and there is no setting that keeps it. Three discovery
  requests and one small reader replace them.
- **The store issues its own tokens.** The alternative was to hand out the
  server's and argue that an identical string is harmless. Its own make the
  contract's rule on foreign tokens true as written, for one more field.
- **Only the latest token is valid.** The in-memory fake accepts older ones too.
  Both satisfy the contract, and E1.4 can't depend on the difference if it
  accepts a `FullSync` anywhere.
- **`NoTask` is added to the codec.** The E1.2 plan lists exactly what the codec
  exports. This adds one name, and `decode` still raises only `UnreadableTask`
  and its subclass.
- **S1 is on the full track** although it is about config. It decides what is
  refused, and a mistake in its errors would print a password.

## 9. Refute findings and how each was handled

All five were accepted. None changes the design. The first three are from round
one, the last two from round two.

| Finding | Handled |
| --- | --- |
| A task whose file name contains a literal `%40` is dropped without an error | Reproduced, and it affects list URLs too: `get_calendars` gives `li@st/` for `li%2540st/`. Section 4 now keeps the server's original href for requests and uses a single decode only as the matching key. The store reads the answers from `raw`, not `tree` as the finding suggested, because `tree` is untyped. Covered by S2 criterion 2, S3 criterion 3 (which adds `%2F`, dropped the same way) and S4 criterion 4 |
| The "not a multistatus" rule doesn't reach the requests inside `get_calendars` | `get_calendars` is no longer used. Discovery is three requests, sent like all others through the one function that makes the check (section 4), and a missing principal or home is an error instead of a guess. S2 criterion 6 breaks each of the three requests on its own |
| The timeout has no value and no agreed way to shorten it | 30 seconds, in `calcify.store.client.REQUEST_TIMEOUT`, the one name tests may patch (sections 4 and 5). S2 criterion 7 uses it, and section 4 notes the doubled first wait |
| One task with a control character makes its whole list fail, permanently | Reproduced on both servers. Section 4 (Garbled text) splits a multiget whose answer isn't well-formed XML down to single objects, and leaves out one whose own answer can't be parsed. A check request without the text tells that apart from a server that is broken for everything, which stays a `StoreError`. The finding's suggestion ran the check only if nothing could be read; here it runs for every bad object, which is one rule and lets a sync whose only change is a bad task succeed. Malformed XML has its own private error, caught as `SyntaxError`. Covered by S3 criteria 11 and 12, and S4 criteria 6 and 11 (three requests for such an edit) |
| S4 criterion 8 contradicts the token rule when servers issue identical tokens | Took the first option: the store issues its own random token and keeps the server's in the record (section 4, Tokens). Criterion 8 now tests the two hard cases, two stores with the same unchanged list and two empty lists |
