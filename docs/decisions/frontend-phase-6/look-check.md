# Decisions: front-end phase 6 look check

## Accepted as is

- The `[testing]` table is refused unless `public_url` is on `localhost`, a loopback address or a private network: `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16` or `fc00::/7`. Every other address is refused, link-local, carrier-grade NAT, `0.0.0.0` and public addresses mapped into IPv6 included, and so is every host name other than `localhost`. The reason is that a seeded test server has to be opened from a phone on the home network for a look check. This replaces the narrower "on this machine" rule that `docs/decisions/frontend-foundation/calcify-c9e.md` described. Tightening the guard back to loopback only, or widening it past these networks, is a change to this decision and not a fix. The rule is one function, `_on_this_machine_or_its_network` in `src/calcify/config.py`, and `tests/test_config.py` covers both sides. (decided by Dan in calcify-ekk, recorded by triage, 2027-01-01)
- The design doc still gets no line for the `[testing]` table, for the reason in `calcify-c9e.md`: section 3.1 lists what a deployed calcify keeps in its config file, and the table is test support. The README's config section and the Frontend section of `.claude/review-loop.md` describe the rule. (decided by triage, 2027-01-01)
- An empty `CALCIFY_BROWSER_HOST` is not treated as unset. The stack then builds `http://:8100` as `public_url`, which the config loader refuses at startup, so nothing is exposed. `CALCIFY_BROWSER_PORT` and `CALCIFY_BROWSER_PUBLIC_URL` treat empty the same way. Only `CALCIFY_BROWSER_TODAY` falls back when empty, because calcify-ekk's acceptance criteria ask for that. (decided by triage, 2027-01-01)

## Deferred

## Rework agreed

- The `[testing]` line in `docs/decisions/frontend-foundation/calcify-c9e.md` names the current rule, "on this machine or a private network", and points to this file. A decisions file is binding on later agents, and the older wording read as a rule to tighten the guard back to. (decided by triage, 2027-01-01)

## Review-pass rules

- `http://8.8.8.8\@192.168.1.1` as `public_url` passes the `[testing]` guard, because `urlsplit` reads the private address as the host. It is not raised as a finding: the value is hand-crafted, the operator writes it in their own config file, and the server is then reached at the private address it names. (decided by triage, 2027-01-01)
