"""The interface every change source has."""

from collections.abc import Awaitable, Callable
from typing import Never, Protocol


class ChangeSource(Protocol):
    async def run(self, sync: Callable[[], Awaitable[None]]) -> Never:
        """Call ``sync`` whenever the server may have changed, until cancelled."""
        ...
