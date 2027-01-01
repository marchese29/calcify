from datetime import date

import pytest

from calcify.model.first_dates import first_date_gained
from calcify.model.templates import CalendarSchedule, NoSchedule, Schedule

UNDATED = CalendarSchedule('FREQ=DAILY', None)
DATED = CalendarSchedule('FREQ=DAILY', date(2035, 1, 1))


@pytest.mark.parametrize(
    ('before', 'after', 'gained'),
    [
        (UNDATED, DATED, date(2035, 1, 1)),
        (DATED, DATED, None),
        (NoSchedule(), NoSchedule(), None),
    ],
    ids=['gained', 'dated already', 'not a calendar'],
)
def test_the_first_date_a_schedule_gained(before: Schedule, after: Schedule, gained: date | None):
    assert first_date_gained(before, after) == gained
