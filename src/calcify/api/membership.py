"""Every change to the members, made in the database and then told to the open streams (design doc 6.9 and 7.1)."""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Self

from fastapi.concurrency import run_in_threadpool

from calcify.api.wire import MemberRemovedEvent, MemberUpsertedEvent, wire_member
from calcify.db import Database, Identity, SignIn
from calcify.model.tasks import Member, MemberId

MAX_PENDING_MEMBER_CHANGES = 100

type MemberChange = MemberUpsertedEvent | MemberRemovedEvent


class _Pending:
    """The member changes one subscriber has yet to read, ended if it falls too far behind."""

    def __init__(self, limit: int):
        # The limit is checked in `put`: to a `Queue`, a size of zero means no limit.
        self._limit = limit
        self._queue: asyncio.Queue[MemberChange] = asyncio.Queue()

    def __aiter__(self) -> Self:
        return self

    async def __anext__(self) -> MemberChange:
        try:
            return await self._queue.get()
        except asyncio.QueueShutDown:
            raise StopAsyncIteration from None

    def put(self, change: MemberChange):
        """Queue a change, unless the subscriber has been ended."""
        if self._queue.qsize() >= self._limit:
            self.end()
        try:
            self._queue.put_nowait(change)
        except asyncio.QueueShutDown:
            pass

    def end(self):
        """Drop what is queued, and stop the iteration."""
        self._queue.shutdown(immediate=True)


@dataclass(frozen=True, slots=True)
class MemberSubscription:
    """``members`` and ``changes`` are of one moment: no change is missed or repeated between them.

    ``changes`` end when the subscriber falls too far behind, or when its own member is removed.
    """

    members: tuple[Member, ...]
    changes: AsyncIterator[MemberChange]


class Membership:
    """The one way ``calcify.api`` changes the members. Use it from one event loop."""

    def __init__(self, database: Database, *, max_pending: int = MAX_PENDING_MEMBER_CHANGES):
        self._database = database
        self._max_pending = max_pending
        # Held over a change and its telling, and over a read and its subscribing, so that neither splits the other.
        self._lock = asyncio.Lock()
        self._subscribers: dict[_Pending, MemberId] = {}

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    @asynccontextmanager
    async def subscribe(self, member_id: MemberId) -> AsyncGenerator[MemberSubscription]:
        """The current members and the changes after them, for a stream of the member ``member_id``."""
        pending = _Pending(self._max_pending)
        async with self._lock:
            members = await run_in_threadpool(self._database.members)
            self._subscribers[pending] = member_id
        try:
            yield MemberSubscription(members, pending)
        finally:
            del self._subscribers[pending]
            pending.end()

    async def sign_in(self, identity: Identity) -> SignIn:
        async with self._lock:
            signed_in = await run_in_threadpool(self._database.sign_in, identity)
            if signed_in.joined:
                self._tell(MemberUpsertedEvent(wire_member(signed_in.member)))
        return signed_in

    async def rename(self, member_id: MemberId, name: str) -> Member:
        """Returns the member as renamed. Raises ``NoSuchMember``."""
        async with self._lock:
            member = await run_in_threadpool(self._database.rename_member, member_id, name)
            self._tell(MemberUpsertedEvent(wire_member(member)))
        return member

    async def remove(self, member_id: MemberId) -> Member:
        """Returns the member as they were. Raises ``NoSuchMember``."""
        async with self._lock:
            member = await run_in_threadpool(self._database.remove_member, member_id)
            # Ended first, so that the removed member is not told of it.
            for pending, subscriber in self._subscribers.items():
                if subscriber == member.id:
                    pending.end()
            self._tell(MemberRemovedEvent(wire_member(member)))
        return member

    def _tell(self, change: MemberChange):
        for pending in self._subscribers:
            pending.put(change)
