"""The event stream (design doc 7.1)."""

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

router = APIRouter(tags=['events'])


@router.get('/events', response_class=StreamingResponse)
async def stream_events() -> StreamingResponse:
    """Server-sent events: a ``snapshot`` first, then every change while the client stays connected."""
    raise NotImplementedError
