# E5.2 Hosting the web app: review decisions

## Accepted as is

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

## Review-pass rules

- A parametrized test states one claim. When the expected answer depends on a
  parameter, split the cases into separate tests and do not branch inside the
  test body. (decided by triage, 2027-01-01)
