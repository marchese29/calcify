"""Every change to the templates, made in the database and then told to the subscribers."""

import asyncio
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, date, datetime

from fastapi.concurrency import run_in_threadpool

from calcify.db import Database, NoSuchTemplate
from calcify.model.changes import TemplateAdded, TemplateChange, TemplateDeleted, TemplateStarted, TemplateUpdated
from calcify.model.ports import TemplateSubscription
from calcify.model.tasks import TemplateId
from calcify.model.templates import CalendarSchedule, Template
from calcify.subscriber import Changes

MAX_PENDING_TEMPLATE_CHANGES = 100


def _utc_now() -> datetime:
    return datetime.now(UTC)


class TemplateCatalog:
    """The one way the templates are changed, a ``TemplateFeed`` and ``FirstDates``. Use it from one event loop."""

    def __init__(
        self,
        database: Database,
        *,
        now: Callable[[], datetime] = _utc_now,
        max_pending: int = MAX_PENDING_TEMPLATE_CHANGES,
    ):
        """``now`` times each edit. It must be the clock that a new task's ``created`` is read from."""
        self._database = database
        self._now = now
        self._max_pending = max_pending
        # Held over a change and its telling, and over a read and its subscribing, so that neither splits the other.
        self._lock = asyncio.Lock()
        self._subscribers: set[Changes[TemplateChange]] = set()

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    @asynccontextmanager
    async def subscribe(self) -> AsyncGenerator[TemplateSubscription]:
        """The templates and the changes after them. The changes end when the subscriber falls too far behind."""
        pending = Changes[TemplateChange](self._max_pending)
        async with self._lock:
            templates = await run_in_threadpool(self._database.templates)
            self._subscribers.add(pending)
        try:
            yield TemplateSubscription(templates, pending)
        finally:
            self._subscribers.remove(pending)
            pending.end()

    async def add(self, template: Template):
        """The id must be new."""
        async with self._lock:
            await run_in_threadpool(self._database.add_template, template)
            self._tell(TemplateAdded(template))

    async def change(
        self, template_id: TemplateId, change: Callable[[Template], Template], *, change_open_instances: bool
    ) -> Template:
        """Stores what ``change`` makes of the template, and returns it. Raises ``NoSuchTemplate``.

        No other change comes between the read and the write. ``change_open_instances`` is told with the edit.
        """
        async with self._lock:
            before = await run_in_threadpool(self._database.template, template_id)
            if before is None:
                raise NoSuchTemplate(template_id)
            after = change(before)
            # before it is stored, so that no instance is made from `after` any earlier
            at = self._now()
            await run_in_threadpool(self._database.replace_template, after)
            self._tell(TemplateUpdated(before, after, at, change_open_instances))
        return after

    async def set_first_date(self, template: Template, starts: date) -> Template | None:
        """As ``FirstDates`` says."""
        async with self._lock:
            held = await run_in_threadpool(self._database.template, template.id)
            if held is None or not isinstance(held.schedule, CalendarSchedule) or held.schedule != template.schedule:
                return held
            after = replace(held, schedule=replace(held.schedule, starts=starts))
            await run_in_threadpool(self._database.replace_template, after)
            self._tell(TemplateStarted(after))
        return after

    async def remove(self, template_id: TemplateId):
        """Raises ``NoSuchTemplate``."""
        async with self._lock:
            template = await run_in_threadpool(self._database.remove_template, template_id)
            self._tell(TemplateDeleted(template))

    def _tell(self, change: TemplateChange):
        for pending in self._subscribers:
            pending.put(change)
