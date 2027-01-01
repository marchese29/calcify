"""The front end: a folder of static files, served everywhere outside ``/api`` and ``/auth`` [7.4]."""

import re
from pathlib import Path

from fastapi import FastAPI
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles
from starlette.types import Receive, Scope, Send

_SERVER_PATHS = re.compile(r'/(api|auth)(/|\Z)')


def serve_front_end(app: FastAPI, directory: Path):
    """Serve ``directory`` where no route of ``app`` matches, and its ``index.html`` where it has no file.

    Where there is no ``index.html``, as before the web client is built, ``not-built.html`` stands in for it.
    A browser checks either page again on every load, as an old one names scripts that an upgrade removes.

    Not ``app.frontend``, whose fallback depends on ``Accept`` and covers ``/api``, and not a mount at ``/``, which
    takes over the 405s and slash redirects of the API.
    """
    files = StaticFiles(directory=directory)
    # The router calls this only when no route matches, not even in part.
    not_found = app.router.default

    async def front_end(scope: Scope, receive: Receive, send: Send):
        if scope['type'] != 'http' or _SERVER_PATHS.match(scope['path']):
            await not_found(scope, receive, send)
            return
        path = files.get_path(scope)
        try:
            response = await files.get_response(path, scope)
        except HTTPException as error:
            if error.status_code != 404:
                raise
            path = 'index.html' if (directory / 'index.html').is_file() else 'not-built.html'
            response = await files.get_response(path, scope)
        if path in ('index.html', 'not-built.html'):
            response.headers['cache-control'] = 'no-cache'
        await response(scope, receive, send)

    app.router.default = front_end
