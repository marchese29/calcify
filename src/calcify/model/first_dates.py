"""Saving the first date that a calendar schedule without one gains."""

from collections.abc import Callable
from datetime import date

from calcify.model.ports import FirstDates
from calcify.model.templates import CalendarSchedule, Schedule, Template


def first_date_gained(before: Schedule, after: Schedule) -> date | None:
    """The first date of ``after``, if ``before`` is a calendar without one, else ``None``."""
    match before, after:
        case CalendarSchedule(starts=None), CalendarSchedule(starts=date() as starts):
            return starts
        case _:
            return None


async def saved_first_date(
    template: Template, dated: Callable[[Schedule], Schedule], first_dates: FirstDates
) -> Template | None:
    """``template``, with the first date that ``dated`` gives its schedule saved, if it had none.

    ``None`` if the template is gone. Raises ``UnwritableTask`` as ``dated`` does.
    """
    # again if the schedule was edited before the date could be saved
    while (starts := first_date_gained(template.schedule, dated(template.schedule))) is not None:
        saved = await first_dates.set_first_date(template, starts)
        if saved is None:
            return None
        template = saved
    return template
