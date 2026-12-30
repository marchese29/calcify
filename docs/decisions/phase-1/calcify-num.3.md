# E1.3 CalDAV store and sync: decisions

Epic: `calcify-num.3`. This file ranks below the design, the phase plan and
the epic plan.

## Accepted as is

- The defaults for `exclude_lists` and `poll_interval_seconds` are written
  twice: on `CalDavConfig` in `calcify.model.config` and on the loader's
  `_CalDavTable` in `src/calcify/config.py`. The loader always passes both
  values, so the file's defaults are the loader's. Both come from phase plan
  1.4, and each side has a test that pins 45 and the empty value. The loader
  can't read the model's defaults without reflection, because the dataclass
  uses slots, and this epic may not touch `calcify.model`. A change to either
  default starts in phase plan 1.4 and is made in both places. (decided by
  triage, 2026-12-29)

## Deferred

- The config loader checks only what epic plan section 3 lists, so some values
  that can't work still load: an empty `database` (which becomes the current
  directory), an empty `username`, `password`, `client_id` or `client_secret`,
  a URL with a port that isn't a number or is out of range, a URL with spaces
  in it, and a `public_url` with a query or fragment (the redirect URI is that
  value plus `/auth/oidc/callback`, so the path lands after the query). Each
  fails later, at startup or on the first request, with an error that doesn't
  name the config key. Refusing them is a few lines in `_http_url` and a
  non-empty string type in `src/calcify/config.py`, with one row each in
  `tests/test_config.py`, but it changes which config files calcify accepts,
  so it needs a line in epic plan section 3 first. (decided by triage,
  2026-12-29)

## Rework agreed

- Discovery starts from the client's own URL (`str(client.url)`), which
  python-caldav has stripped of any user and password, and not from
  `config.url`. A `caldav.url` written as `http://user:password@host/` would
  otherwise put the password in the request URL, and from there in the
  exceptions chained to a `StoreError`. A test formats the traceback of a
  `StoreError` for such a URL and finds no password in it. (decided by triage,
  2026-12-29)
- A principal or home href that `urljoin` can't parse is a `StoreError` with
  the `ValueError` chained, like any other unusable answer. Callers handle
  only `StoreError`. (decided by triage, 2026-12-29)
- Every rule of the request function that epic plan section 4 states has a
  scripted test that fails without it. For S2 that added a well-formed page
  that isn't a multistatus with status 207, and a redirected discovery request
  whose relative href resolves against the redirect's target. (decided by
  triage, 2026-12-29)
- The test for a server that never answers runs under its own limit of 10
  seconds, so a lost timeout fails that test by name instead of hanging the
  run. (decided by triage, 2026-12-29)
- Helpers in `tests/store/` that write to the test server raise
  `CalDavServerError` when it refuses, as `tests/support/caldav_client.py`
  does, and take the namespace declarations from its `NAMESPACES`. A refusal
  by the server never shows up as a failed assertion. (decided by triage,
  2026-12-29)
- An object's ETag and text from a multiget travel as a small frozen type with
  named fields, built where the answer is checked. The check request that asks
  for the ETag alone is its own narrow case and returns no such value. No
  result's meaning depends on the order of a list of property tags. `sync` and
  the writes of E2.1 read the same answer, and add fields to that type.
  (decided by triage, 2026-12-29)
- An entry of a sync report with status 507 is the truncation marker whatever
  its href, as epic plan section 4 defines it, and is never taken for an
  object. The comparison of an entry's key with the list's key only drops the
  list naming itself. (decided by triage, 2026-12-29)
- `codec.decode` raises `NoTask` only when every top-level component of the
  text is a `VCALENDAR` and none holds a VTODO. Text with any other top-level
  component and no VTODO inside a `VCALENDAR`, such as a bare `VTODO`, is a
  plain `UnreadableTask`, so the store logs it instead of dropping it in
  silence. Text that decodes today still decodes. (decided by triage,
  2026-12-29)
- A scripted test answers a `sync` report in two pages, with a deletion on
  the first and a change on the second, and checks both `removed` and
  `upserted`. `load` ignores the deletions a report names and `sync` depends
  on them, so the paged tests of `load` don't cover them, and the test servers
  don't page a report this small. A deletion lost between pages is never named
  again by the server, so the task would stay in the local copy until a full
  load. (decided by triage, 2026-12-29)

## Review-pass rules
