# calcify

A chore tracker and reminder app that keeps all of its data in CalDAV. Chores are
stored as ordinary CalDAV tasks (VTODO), so any reminders client still works on
them, including Apple Reminders and Siri on an iPhone. calcify adds the features
those clients don't have.

Status: scaffold only. Every API route from the design doc exists with typed
request and response bodies, but each handler raises `NotImplementedError`.
The dev server shows the schema at `/docs`.

## Develop

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync                                                # install deps into .venv
uv run uvicorn calcify.app:app --reload                # dev server with reload, :8000
uv run calcify                                         # plain server, :8000
curl localhost:8000/                                   # {"message":"Hello, world"}
uv run pytest                                          # tests
uv run ruff check && uv run ruff format --check        # lint
uv run basedpyright                                    # type check
```
