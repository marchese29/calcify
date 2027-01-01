# E5.2 Hosting the web app: review decisions

## Accepted as is

- The story of the failed sign-in page (`calcify-dtz.2.2`) edits
  `tests/test_api_events.py`, which the epic plan lists for S3 and not for S2.
  `test_a_failed_sign_in_sends_nothing` pinned the 500 that the plan's 2.2
  replaces with the 302, so the file belongs to the story. S3 is stacked on S2,
  so no parallel lane edits it. (decided by triage, 2027-01-01)

## Deferred

## Rework agreed

- `calcify.frontend` decides who answers a path from `scope['path']` alone and
  has no handling of an ASGI `root_path`. No record asks for calcify to run
  below a root path, and Starlette's own rule for removing one
  (`starlette._utils.get_route_path`) is private, so a copy of it here would
  drift from the router's. Running below a root path is a design change that
  starts in the design doc. (decided by triage, 2027-01-01)
- The check that an API route exists only under `/api` is three tests in
  `tests/test_api_session.py`: every route is 401 at its `/api` path, a `GET`
  without the prefix is the index page, and any other method without the
  prefix is 405. No test picks its expected answer from the method.
  (decided by triage, 2027-01-01)
- A test that expects a sign-in to work checks the status and the `Location`
  together, `(302, '/')`. A failed sign-in is a 302 too, so the status alone
  does not tell the two apart. This holds for `provider_sign_in` and the two
  join tests in `tests/test_api_events.py`. (decided by triage, 2027-01-01)

## Review-pass rules

- A parametrized test states one claim. When the expected answer depends on a
  parameter, split the cases into separate tests and do not branch inside the
  test body. (decided by triage, 2027-01-01)
