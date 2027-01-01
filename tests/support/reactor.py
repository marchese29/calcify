"""A reactor that runs as calcify's does, beside the app that a route test serves."""

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from functools import partial
from typing import override

from calcify.api import Context
from calcify.db import StoredCheckpoint, StoredDefinitions
from calcify.reactor import Reactor, TaskActions
from calcify.state import State
from tests.support.account import TIMEZONE

LIMIT = 10
"""Seconds to wait for what should happen at once."""


class SavedCheckpoint(StoredCheckpoint):
    """Tells of each save, the last thing the reactor does for a sync."""

    def __init__(self, context: Context):
        super().__init__(context.database)
        self.saved: asyncio.Queue[None] = asyncio.Queue()

    @override
    async def save(self, at: datetime):
        await super().save(at)
        self.saved.put_nowait(None)


@asynccontextmanager
async def reacting(context: Context, state: State) -> AsyncGenerator[Callable[[], Awaitable[None]]]:
    """Runs a reactor, as calcify does. Gives ``settled``, which syncs and waits until it has handled all up to then."""
    definitions = StoredDefinitions(context.database)
    checkpoint = SavedCheckpoint(context)
    now = partial(datetime.now, UTC)
    reactor = Reactor(
        feed=state,
        templates=context.templates,
        reader=state,
        definitions=definitions,
        checkpoint=checkpoint,
        actions=TaskActions(
            writer=state,
            reader=state,
            definitions=definitions,
            first_dates=context.templates,
            timezone=TIMEZONE,
            now=now,
            kept_etags=context.kept_etags,
        ),
        now=now,
    )

    async def settled():
        while not checkpoint.saved.empty():
            checkpoint.saved.get_nowait()
        await state.sync()
        # the reactor has handled every change up to the end of that sync
        await checkpoint.saved.get()

    running = asyncio.create_task(reactor.run())
    try:
        async with asyncio.timeout(LIMIT):
            # the first save: the reactor has subscribed
            await checkpoint.saved.get()
            yield settled
    finally:
        _ = running.cancel()
        _ = await asyncio.wait((running,))
