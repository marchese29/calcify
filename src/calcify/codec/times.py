"""Dates and times as a VTODO writes them.

``icalendar`` caches custom timezones by ``TZID`` for the whole process, so its parsed times are never used here: the
raw value and ``TZID`` are resolved against the object's own ``VTIMEZONE`` components.
"""

import re
from collections.abc import Mapping
from datetime import UTC, datetime, time, timedelta, tzinfo
from zoneinfo import ZoneInfo

from icalendar import Timezone, vDate, vDatetime
from icalendar.timezone.tzp import TZP

from calcify.model.tasks import DueDate

# `strptime` alone also takes fields with a digit missing
_WRITTEN_FORM = re.compile(r'[0-9]{8}(T[0-9]{6}Z?)?')
_UTC_KEYS = frozenset({'UTC', 'Etc/UTC'})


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


def write_time(value: DueDate, timezone: ZoneInfo) -> tuple[str, ZoneInfo | None]:
    """What follows a property name for ``value``, and the zone it names. ``timezone`` is the household's."""
    if not isinstance(value, datetime):
        return f';VALUE=DATE:{vDate(value).to_ical().decode()}', None
    zone = value.tzinfo if isinstance(value.tzinfo, ZoneInfo) else timezone
    # a zero offset is UTC, but a named zone that is at zero for part of the year is not
    is_utc = value.utcoffset() == timedelta(0) and not isinstance(value.tzinfo, ZoneInfo)
    if not is_utc and zone.key not in _UTC_KEYS:
        local = _wall_time(value.astimezone(zone))
        # not so in the second pass through the hour repeated when daylight saving ends
        if instant(read_time(local, zone.key, {}, timezone)) == instant(value):
            return f';TZID={zone.key}:{local}', zone
    return write_utc(value), None


def as_read(value: DueDate | None, timezone: ZoneInfo) -> DueDate | None:
    """``value`` as it reads back once written, in the zone it is written in."""
    if not isinstance(value, datetime):
        return value
    return value.astimezone(write_time(value, timezone)[1] or ZoneInfo('UTC'))


def write_utc(value: datetime) -> str:
    """What follows a property name for ``value`` in UTC."""
    return f':{_wall_time(value.astimezone(UTC))}Z'


def _wall_time(value: datetime) -> str:
    return vDatetime(value.replace(tzinfo=None)).to_ical().decode()


def instant(value: object) -> object:
    """``value`` ready to compare: a time in UTC, anything else as it is.

    Plain ``==`` on times is wrong in the hour repeated when daylight saving ends.
    """
    return value.astimezone(UTC) if isinstance(value, datetime) else value


def at_midnight(value: DueDate, timezone: ZoneInfo) -> datetime:
    """``value`` as a time, a day meaning its midnight in ``timezone``."""
    return value if isinstance(value, datetime) else datetime.combine(value, time(), timezone)
