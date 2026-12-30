# calcify

A chore tracker and reminder app that keeps all of its data in CalDAV. Chores are
stored as ordinary CalDAV tasks (VTODO), so any reminders client still works on
them, including Apple Reminders and Siri on an iPhone. calcify adds the features
those clients don't have.

Status: scaffold. Every API route from the design doc exists with typed request
and response bodies. All but `GET /auth/login` and the OIDC callback need a
session. Sign-in through OpenID Connect, `GET /me`, `POST /auth/logout` and the
`GET /events` stream are implemented; the other handlers raise
`NotImplementedError`. `calcify.app` attaches neither sign-in nor the local copy
until E1.8, so the dev server can't sign anyone in yet and the stream gets no
data from it. It shows the schema at `/docs`.

## Develop

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync                                                # install deps into .venv
uv run uvicorn calcify.app:app --reload                # dev server with reload, :8000
uv run calcify                                         # plain server, :8000
curl localhost:8000/                                   # {"message":"Hello, world"}
uv run pytest                                          # tests
uv run pytest phase_tests                              # phase tests, expected to fail until their phase is done
uv run ruff check && uv run ruff format --check        # lint
uv run basedpyright                                    # type check
```

## Phase gate

Tests use a Radicale server, on pull requests too. At a phase gate they also run
against Stalwart. Both commands need Docker:

```bash
uv run pytest --caldav-server=stalwart
uv run pytest phase_tests --caldav-server=stalwart --runxfail
```

The second fails until phase 1 is done.
