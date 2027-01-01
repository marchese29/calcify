"""Schedules on their own, apart from any template (design doc 7.3)."""

from fastapi import APIRouter

from calcify.api.context import AttachedContext
from calcify.api.refusals import answering_refusals
from calcify.api.schemas import ScheduleDate, SchedulePreviewRequest
from calcify.api.template_bodies import to_due_rule, to_schedule
from calcify.model.schedules import preview

router = APIRouter(prefix='/schedules', tags=['schedules'])


# a plain `def`, which runs in a thread: a search from long before `day` takes seconds
@router.post('/preview')
def preview_schedule(body: SchedulePreviewRequest, context: AttachedContext) -> list[ScheduleDate]:
    """The next few dates a schedule and due rule would give, counted from a day. Saves nothing."""
    with answering_refusals(takes_if_match=False):
        schedule, rule = to_schedule(body.schedule), to_due_rule(body.due_rule)
        occurrences = preview(schedule, rule, day=body.day, timezone=context.timezone)
    return [ScheduleDate(schedule_date=each.schedule_date, due=each.due) for each in occurrences]
