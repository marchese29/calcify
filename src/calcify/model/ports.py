"""The seams between modules, so each can be built against fakes of the others."""

from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

from calcify.model.changes import Change, SyncFinished, TemplateChange
from calcify.model.tasks import ETag, ListId, Member, Task, TaskList, TaskUid, TemplateId
from calcify.model.templates import Template

type SyncToken = str
"""Opaque outside the store. Valid only for the store instance that issued it, so never saved across restarts."""


class StoreError(Exception):
    """The server could not be reached or gave an unusable answer.

    The local copy keeps what it had, and the next poll tries again.
    """


class Conflict(Exception):
    """The task is not at the ETag the write was made against."""


class NotFound(Exception):
    """No such task list, or no such task in it."""


class WrongStatus(Exception):
    """The task's status does not allow the change, such as editing a finished task."""


class UnwritableTask(ValueError):
    """The task has values that can't be stored."""


@dataclass(frozen=True, slots=True)
class FullSync:
    """Everything in a list, replacing what was held."""

    tasks: tuple[Task, ...]
    token: SyncToken


@dataclass(frozen=True, slots=True)
class DeltaSync:
    """What changed in a list since the given token."""

    upserted: tuple[Task, ...]
    removed: tuple[TaskUid, ...]
    token: SyncToken


class TaskStore(Protocol):
    """Implemented by calcify.store and by the in-memory fake. Used by calcify.state.

    A store is stateful. A sync report names a deleted object by its href, which need not contain the UID, so the store
    keeps an href-to-UID map, filled by its earlier ``load`` and ``sync`` calls, and fills ``removed`` from it.

    One object that can't be read is logged and left out. It doesn't fail its list.
    """

    async def lists(self) -> Sequence[TaskList]:
        """The task lists the config chooses. Collections that can't hold tasks are never among them."""
        ...

    async def load(self, list_id: ListId) -> FullSync: ...

    async def sync(self, list_id: ListId, token: SyncToken) -> FullSync | DeltaSync:
        """Changes since ``token``.

        Returns a ``FullSync`` when this instance did not issue the token, or when the server refuses it. The caller
        never sees the refusal.
        """
        ...


class WritableTaskStore(TaskStore, Protocol):
    """Implemented by calcify.store and by the in-memory fake. Used by calcify.state."""

    async def create(self, task: Task) -> Task: ...
    async def update(self, task: Task) -> Task: ...
    async def delete(self, task: Task) -> None: ...


class TaskWriter(Protocol):
    """Implemented by calcify.state. Used by calcify.api, and by the reactor from phase 3."""

    async def create(self, task: Task) -> Task: ...
    async def change(
        self, list_id: ListId, uid: TaskUid, change: Callable[[Task], Task], *, if_match: ETag | None
    ) -> Task: ...
    async def delete(self, list_id: ListId, uid: TaskUid, *, if_match: ETag) -> None: ...
    async def sync(self) -> None:
        """Bring the copy up to date after a refused write. A list that can't be synced keeps what it had."""
        ...


@dataclass(frozen=True, slots=True)
class Subscription:
    """``lists``, ``open_tasks`` and ``changes`` are taken at one moment: no change is missed or repeated between them.

    A subscriber that falls too far behind has its ``changes`` ended, and subscribes again for a fresh state.
    """

    lists: tuple[TaskList, ...]
    open_tasks: tuple[Task, ...]
    changes: AsyncIterator[Change]


class TaskFeed(Protocol):
    """Implemented by calcify.state. Used by calcify.api."""

    def subscribe(self) -> AbstractAsyncContextManager[Subscription]: ...


class TaskReader(Protocol):
    """Implemented by calcify.state. Used by the reactor and calcify.api."""

    def tasks(self) -> tuple[Task, ...]:
        """Every held task, finished ones included.

        It does not wait, so subscribing and then calling it, with no ``await`` between, gives the tasks and the
        changes of one moment.
        """
        ...


class SyncRecord(Protocol):
    """What has become of the sync passes. Implemented by calcify.state. Used by calcify.api."""

    @property
    def passes(self) -> int:
        """How many passes have ended, those that raised included and cancelled ones not."""
        ...

    @property
    def last_pass(self) -> SyncFinished | None:
        """The last of them. ``None`` before the first."""
        ...


class PushStream(Protocol):
    """How the push stream is. Implemented by calcify.sources. Used by calcify.api."""

    @property
    def connected(self) -> bool:
        """Whether a stream is open now."""
        ...

    @property
    def healthy(self) -> bool:
        """Whether the stream that is open now has proved healthy."""
        ...


@dataclass(frozen=True, slots=True)
class TemplateSubscription:
    """``templates`` and ``changes`` are taken at one moment."""

    templates: tuple[Template, ...]
    changes: AsyncIterator[TemplateChange]


class TemplateFeed(Protocol):
    """Implemented by calcify.api. Used by its event stream and by the reactor."""

    def subscribe(self) -> AbstractAsyncContextManager[TemplateSubscription]: ...


class FirstDates(Protocol):
    """Implemented by calcify.api. Used by its routes and by the reactor."""

    async def set_first_date(self, template: Template, starts: date) -> Template | None:
        """Give ``template``, a calendar one without a first date, that date, if its stored schedule is still the same.

        Returns the template as it then is, whether or not this call set the date, and ``None`` if it is gone.
        """
        ...


class Definitions(Protocol):
    """What the reactor reads from calcify's database. Implemented by calcify.db."""

    async def template(self, template_id: TemplateId) -> Template | None: ...
    async def members(self) -> tuple[Member, ...]: ...


class Checkpoint(Protocol):
    """How far the reactor has got. Implemented by calcify.db."""

    async def load(self) -> datetime | None: ...
    async def save(self, at: datetime) -> None: ...
