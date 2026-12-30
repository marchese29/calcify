"""The reactor's ``Definitions`` and ``Checkpoint``, over a ``Database``, run off the event loop."""

import asyncio
from datetime import datetime

from calcify.db.database import Database
from calcify.model.tasks import Member, TemplateId
from calcify.model.templates import Template


class StoredDefinitions:
    """``calcify.model.ports.Definitions``: each call reads the database as it then is."""

    def __init__(self, database: Database):
        self._database = database

    async def template(self, template_id: TemplateId) -> Template | None:
        return await asyncio.to_thread(self._database.template, template_id)

    async def members(self) -> tuple[Member, ...]:
        return await asyncio.to_thread(self._database.members)


class StoredCheckpoint:
    """``calcify.model.ports.Checkpoint``."""

    def __init__(self, database: Database):
        self._database = database

    async def load(self) -> datetime | None:
        return await asyncio.to_thread(self._database.load_checkpoint)

    async def save(self, at: datetime):
        await asyncio.to_thread(self._database.save_checkpoint, at)
