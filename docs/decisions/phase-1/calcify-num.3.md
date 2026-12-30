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

## Review-pass rules
