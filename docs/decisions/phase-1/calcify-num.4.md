# E1.4 Local copy and change feed: decisions

Epic: `calcify-num.4`. This file ranks below the design, the phase plan and
the epic plan.

## Accepted as is

## Deferred

## Rework agreed

- `test_a_subscriber_that_falls_behind_is_ended` in
  `tests/state/test_subscribers.py` syncs one more change after the subscriber
  has been ended and while it is still subscribed, and checks that `sync`
  returns and the subscriber that kept up receives the change. An ended
  subscriber stays registered with `State` until its context exits, so every
  later change is put on its shut-down queue. `Changes.put` ignores
  `asyncio.QueueShutDown` for that reason, and without it `sync` raises after
  the list and token are already replaced, which loses the change for every
  other subscriber. Epic plan section 3 promises that an ended subscriber
  holds up no other subscriber and no sync; this test is what protects it.
  (decided by triage, 2026-12-29)

## Review-pass rules
