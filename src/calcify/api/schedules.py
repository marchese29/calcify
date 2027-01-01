"""Schedules on their own, apart from any template (design doc 7.3)."""

from fastapi import APIRouter

from calcify.api.schemas import ScheduleDate, SchedulePreviewRequest

router = APIRouter(prefix='/schedules', tags=['schedules'])


@router.post('/preview')
async def preview_schedule(body: SchedulePreviewRequest) -> list[ScheduleDate]:
    """The next few dates a schedule and due rule would give, counted from a day. Saves nothing."""
    raise NotImplementedError
