"""How syncing is going (design doc 7.3)."""

from fastapi import APIRouter

from calcify.api.context import AttachedContext
from calcify.api.schemas import LastSync, PushStatus, SyncStatus

router = APIRouter(tags=['status'])


# Async, so that what it reads is of one moment.
@router.get('/status')
async def sync_status(context: AttachedContext) -> SyncStatus:
    """The sync passes since calcify started, and the push stream."""
    last, push = context.syncs.last_pass, context.push
    return SyncStatus(
        syncs=context.syncs.passes,
        last_sync=None if last is None else LastSync(began=last.began, complete=last.complete, cause=last.cause),
        push=None if push is None else PushStatus(connected=push.connected, healthy=push.healthy),
    )
