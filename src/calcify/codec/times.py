"""Dates and times as a VTODO writes them.

``icalendar`` caches custom timezones by ``TZID`` for the whole process, so its parsed times are never used here: the
raw value and ``TZID`` are resolved against the object's own ``VTIMEZONE`` components.
"""

import re
from collections.abc import Mapping
from datetime import datetime, time, tzinfo
from zoneinfo import ZoneInfo

from icalendar import Timezone
from icalendar.timezone.tzp import TZP

from calcify.model.tasks import DueDate

# `strptime` alone also takes fields with a digit missing
_WRITTEN_FORM = re.compile(r'[0-9]{8}(T[0-9]{6}Z?)?')


def read_time(value: str, tzid: str | None, vtimezones: Mapping[str, Timezone], timezone: ZoneInfo) -> DueDate:
    """A day, or an aware datetime in a ``ZoneInfo``. ``timezone`` is the household's."""
    if not _WRITTEN_FORM.fullmatch(value):
        raise ValueError(f'not an iCalendar date or time: {value!r}')
    if len(value) == len('YYYYMMDD'):
        return datetime.strptime(value, '%Y%m%d').date()
    parsed = datetime.strptime(value.removesuffix('Z'), '%Y%m%dT%H%M%S')
    if value.endswith('Z'):
        return parsed.replace(tzinfo=ZoneInfo('UTC'))
    if tzid is None:
        return parsed.replace(tzinfo=timezone)
    if (named := _named_zone(tzid)) is not None:
        return parsed.replace(tzinfo=named)
    if tzid in vtimezones:
        return parsed.replace(tzinfo=_custom_zone(vtimezones[tzid])).astimezone(timezone)
    return parsed.replace(tzinfo=timezone)


# icalendar annotates these two returns in a way the type checker can't resolve
def _named_zone(tzid: str) -> tzinfo | None:
    """The zone for an IANA name, plain or vendor-prefixed, or a Windows zone name."""
    return TZP().timezone(tzid)  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]


def _custom_zone(vtimezone: Timezone) -> tzinfo:
    return vtimezone.to_tz(lookup_tzid=False)  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]


def at_midnight(value: DueDate, timezone: ZoneInfo) -> datetime:
    """``value`` as a time, a day meaning its midnight in ``timezone``."""
    return value if isinstance(value, datetime) else datetime.combine(value, time(), timezone)
