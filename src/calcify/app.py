import asyncio
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, closing
from pathlib import Path

from fastapi import FastAPI

from calcify.api import Context, attach
from calcify.api import router as api_router
from calcify.config import ConfigError, load_config
from calcify.db import Database
from calcify.sources import Polling
from calcify.state import load_state
from calcify.store import open_store


def _config_path() -> Path:
    path = os.environ.get('CALCIFY_CONFIG')
    if not path:
        raise ConfigError('CALCIFY_CONFIG is unset or empty: set it to the path of the config file')
    return Path(path)


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Nothing is served until every list has loaded. Any failure up to then ends the process."""
    config = load_config(_config_path())
    with closing(Database(config.database)) as database:
        async with open_store(config.caldav, config.timezone) as store:
            state = await load_state(store)
            attach(app, Context(database, config.public_url, config.oidc, feed=state))
            polling = asyncio.create_task(Polling(config.caldav.poll_interval_seconds).run(state.sync))
            try:
                yield
            finally:
                _ = polling.cancel()
                # Unlike `await polling`, this doesn't raise the task's CancelledError.
                _ = await asyncio.wait([polling])


app = FastAPI(title='calcify', lifespan=_lifespan)
app.include_router(api_router)


@app.get('/')
def root() -> dict[str, str]:
    return {'message': 'Hello, world'}
