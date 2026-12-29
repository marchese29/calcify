"""The seams between modules, so each can be built against fakes of the others."""

from collections.abc import AsyncIterator, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Protocol

from calcify.model.changes import TaskChange
from calcify.model.tasks import ListId, Task, TaskList, TaskUid

type SyncToken = str
"""Opaque outside the store. Valid only for the store instance that issued it, so never saved across restarts."""


class StoreError(Exception):
    """The server could not be reached or gave an unusable answer.

    The local copy keeps what it had, and the next poll tries again.
    """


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
        """Every task list, without excluded lists and collections that can't hold tasks."""
        ...

    async def load(self, list_id: ListId) -> FullSync: ...

    async def sync(self, list_id: ListId, token: SyncToken) -> FullSync | DeltaSync:
        """Changes since ``token``.

        Returns a ``FullSync`` when this instance did not issue the token, or when the server refuses it. The caller
        never sees the refusal.
        """
        ...


@dataclass(frozen=True, slots=True)
class Subscription:
    """``lists``, ``open_tasks`` and ``changes`` are taken at one moment: no change is missed or repeated between them.

    A subscriber that falls too far behind has its ``changes`` ended, and subscribes again for a fresh state.
    """

    lists: tuple[TaskList, ...]
    open_tasks: tuple[Task, ...]
    changes: AsyncIterator[TaskChange]


class TaskFeed(Protocol):
    """Implemented by calcify.state. Used by calcify.api."""

    def subscribe(self) -> AbstractAsyncContextManager[Subscription]: ...
