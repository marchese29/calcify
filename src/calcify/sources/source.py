"""The interface every change source has."""

from collections.abc import Awaitable, Callable
from typing import Never, Protocol

from calcify.model.changes import SyncCause


class ChangeSource(Protocol):
    async def run(self, sync: Callable[[SyncCause], Awaitable[None]]) -> Never:
        """Call ``sync`` whenever the server may have changed, saying why, until cancelled."""
        ...
