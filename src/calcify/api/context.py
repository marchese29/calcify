"""What the routes need at run time, attached to the app by whoever starts it."""

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Request

from calcify.api.membership import Membership
from calcify.api.template_catalog import TemplateCatalog
from calcify.db import Database
from calcify.model.config import OidcConfig
from calcify.model.kept_etags import KeptETags
from calcify.model.ports import PushStream, SyncRecord, TaskFeed, TaskReader, TaskWriter
from calcify.model.tasks import ListId, MemberId


@dataclass(frozen=True, slots=True)
class Context:
    database: Database
    public_url: str
    """The address calcify is reached on, as in the config."""
    oidc: OidcConfig
    feed: TaskFeed
    """The local copy."""
    writer: TaskWriter
    """Writes tasks through the local copy."""
    reader: TaskReader
    """Reads every task of the local copy, finished ones included."""
    syncs: SyncRecord
    """The sync passes of the local copy."""
    membership: Membership
    """Changes the members of ``database``."""
    templates: TemplateCatalog
    """Changes the templates of ``database``."""
    timezone: ZoneInfo
    """The household's, which says what day it is."""
    kept_etags: KeptETags
    """Shared with the reactor, so that its writes don't count as a touch of the instance a skip made."""
    admin: MemberId | None = None
    """The member who may manage members. ``None`` means nobody."""
    push: PushStream | None = None
    """``None`` means push is not set up."""
    keep_alive_seconds: float = 20
    """How often an event stream sends a comment and checks its session."""
    stopping: asyncio.Event = field(default_factory=asyncio.Event)
    """Set once calcify has been told to stop, which ends the event streams."""
    clock: Callable[[], float] = time.time
    """The current time in seconds since the epoch."""
    skipping: asyncio.Lock = field(default_factory=asyncio.Lock)
    """Held by a skip or an unskip from its first read to its last write."""


async def holds_list(feed: TaskFeed, list_id: ListId) -> bool:
    async with feed.subscribe() as subscription:
        return any(task_list.id == list_id for task_list in subscription.lists)


def is_admin(context: Context, member_id: MemberId) -> bool:
    return member_id == context.admin


def attach(app: FastAPI, context: Context):
    app.state.context = context


def attached_context(request: Request) -> Context:
    return request.app.state.context


type AttachedContext = Annotated[Context, Depends(attached_context)]
