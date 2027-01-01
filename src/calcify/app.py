import asyncio
import logging
import os
import signal
import threading
import time
from collections.abc import AsyncGenerator, Callable, Coroutine, Generator
from contextlib import asynccontextmanager, closing, contextmanager
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from types import FrameType
from typing import Any

from fastapi import FastAPI

from calcify.api import Context, Membership, TemplateCatalog, attach
from calcify.api import router as api_router
from calcify.clock import pinned_clock
from calcify.config import ConfigError, load_config
from calcify.db import Database, StoredCheckpoint, StoredDefinitions
from calcify.frontend import serve_front_end
from calcify.model.config import CalDavConfig
from calcify.model.kept_etags import KeptETags
from calcify.reactor import Reactor, TaskActions
from calcify.sources import ChangeSource, JmapPush, Polling, open_jmap_stream
from calcify.state import State, load_state
from calcify.store import open_store

REACTOR_RETRY_SECONDS = 60
"""How long after the reactor ends with an error it is run again."""

_log = logging.getLogger(__name__)


def _config_path() -> Path:
    path = os.environ.get('CALCIFY_CONFIG')
    if not path:
        raise ConfigError('CALCIFY_CONFIG is unset or empty: set it to the path of the config file')
    return Path(path)


type _Handler = Callable[[int, FrameType | None], Any]


@contextmanager
def _stop_signals() -> Generator[asyncio.Event]:
    """An event set by SIGTERM or SIGINT, which still reach the handler that was there before, as uvicorn's.

    Never set outside the main thread, where Python allows no handlers.
    """
    stopping = asyncio.Event()
    if threading.current_thread() is not threading.main_thread():
        yield stopping
        return
    loop = asyncio.get_running_loop()

    def noting(previous: _Handler) -> _Handler:
        def handle(signum: int, frame: FrameType | None):
            # A handler may interrupt any code, so the event is left to the loop to set.
            _ = loop.call_soon_threadsafe(stopping.set)
            previous(signum, frame)

        return handle

    replaced: dict[signal.Signals, _Handler] = {}
    try:
        for signum in (signal.SIGTERM, signal.SIGINT):
            previous = signal.getsignal(signum)
            # A signal left to its default or ignored is not wrapped, so that it keeps that effect.
            if callable(previous):
                replaced[signum] = previous
                _ = signal.signal(signum, noting(previous))
        yield stopping
    finally:
        for signum, previous in replaced.items():
            _ = signal.signal(signum, previous)


class StoppedError(Exception):
    """calcify was told to stop before it had started."""


async def _unless_stopped[T](work: Coroutine[Any, Any, T], stopping: asyncio.Event) -> T:
    """The result of ``work``. If ``stopping`` is set first, ``work`` is cancelled and this raises ``StoppedError``."""
    working = asyncio.create_task(work)
    stopped = asyncio.create_task(stopping.wait())
    try:
        _ = await asyncio.wait((working, stopped), return_when=asyncio.FIRST_COMPLETED)
    finally:
        _ = stopped.cancel()
        _ = working.cancel()
        # It has to be over before what it uses is closed.
        _ = await asyncio.wait([working])
    if working.cancelled():
        raise StoppedError('told to stop before it had started')
    return working.result()


async def _keep_running(reactor: Reactor):
    """Run the reactor, and again after each error, until cancelled."""
    while True:
        try:
            await reactor.run()
        except Exception:
            _log.exception('the reactor stopped, and is run again in %s seconds', REACTOR_RETRY_SECONDS)
        await asyncio.sleep(REACTOR_RETRY_SECONDS)


def push_source(caldav: CalDavConfig) -> JmapPush | None:
    """The push source, where ``jmap_url`` sets one up."""
    if caldav.jmap_url is None:
        return None
    return JmapPush(partial(open_jmap_stream, caldav.jmap_url, caldav.username, caldav.password))


def change_sources(
    caldav: CalDavConfig, state: State, reactor: Reactor, push: JmapPush | None
) -> tuple[ChangeSource, ...]:
    """What decides when the copy syncs. With push, polling is quick while something is wrong."""
    if push is None:
        return (Polling(caldav.poll_interval_seconds),)

    def quickly() -> bool:
        return not state.last_pass_complete or reactor.step_waits or not push.healthy

    return (Polling(caldav.poll_interval_seconds, quickly), push)


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Nothing is served until every list has loaded. Any failure up to then ends the process."""
    with _stop_signals() as stopping:
        config = load_config(_config_path())
        clock = time.time
        if config.pinned_today is not None:
            _log.warning('FOR TESTS ONLY: today is pinned to %s', config.pinned_today)
            clock = pinned_clock(config.pinned_today, config.timezone)

        def now() -> datetime:
            return datetime.fromtimestamp(clock(), UTC)

        # Sessions stay on the real clock: how long one lasts is not about what day it is.
        with closing(Database(config.database)) as database:
            async with open_store(config.caldav, config.timezone, now=now) as store:
                state = await _unless_stopped(load_state(store, now=now), stopping)
                membership = Membership(database)
                templates = TemplateCatalog(database, now=now)
                push = push_source(config.caldav)
                kept_etags = KeptETags()
                context = Context(
                    database,
                    config.public_url,
                    config.oidc,
                    state,
                    state,
                    state,
                    state,
                    membership,
                    templates,
                    config.timezone,
                    kept_etags,
                    config.admin,
                    push=push,
                    stopping=stopping,
                    clock=clock,
                )
                attach(app, context)
                definitions = StoredDefinitions(database)
                reactor = Reactor(
                    feed=state,
                    templates=templates,
                    reader=state,
                    definitions=definitions,
                    checkpoint=StoredCheckpoint(database),
                    actions=TaskActions(
                        writer=state,
                        reader=state,
                        definitions=definitions,
                        first_dates=templates,
                        timezone=config.timezone,
                        now=now,
                        kept_etags=kept_etags,
                    ),
                    now=now,
                )
                sources = change_sources(config.caldav, state, reactor, push)
                background = (
                    *(asyncio.create_task(source.run(state.sync)) for source in sources),
                    asyncio.create_task(_keep_running(reactor)),
                )
                try:
                    yield
                finally:
                    for task in background:
                        _ = task.cancel()
                    # Unlike awaiting them, this doesn't raise their CancelledError.
                    _ = await asyncio.wait(background)


# Everything outside /api and /auth belongs to the front end (design doc 7).
app = FastAPI(
    title='calcify',
    lifespan=_lifespan,
    openapi_url='/api/openapi.json',
    docs_url='/api/docs',
    redoc_url=None,
    swagger_ui_oauth2_redirect_url=None,
)
app.include_router(api_router)
serve_front_end(app, Path(__file__).parent / 'web')
