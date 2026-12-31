"""Dates and times as a VTODO writes them.

``icalendar`` caches custom timezones by ``TZID`` for the whole process, so its parsed times are never used here: the
raw value and ``TZID`` are resolved against the object's own ``VTIMEZONE`` components.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from zoneinfo import ZoneInfo

from icalendar import Timezone, vDate, vDatetime
from icalendar.timezone.tzp import TZP

from calcify.model.tasks import DueDate

LAST_YEAR = 2100
"""The last year calcify writes a VTIMEZONE for, or a new due or start date in."""

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
# `strptime` alone also takes fields with a digit missing
_WRITTEN_FORM = re.compile(r'[0-9]{8}(T[0-9]{6}Z?)?')
_UTC_KEYS = frozenset({'UTC', 'Etc/UTC'})


@dataclass(frozen=True, slots=True)
class ZonedTime:
    """A time written with a TZID."""

    zone: ZoneInfo
    wall: datetime
    """The local time, naive."""


def read_time(value: str, tzid: str | None, vtimezones: Mapping[str, Timezone], timezone: ZoneInfo) -> DueDate:
    """A day, or an aware datetime in the zone the line names, the object's own VTIMEZONE included.

    A floating time, an unknown TZID and one whose VTIMEZONE is too broken to use are read in ``timezone``, the
    household's.
    """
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
    if tzid in vtimezones and (custom := _in_vtimezone(parsed, vtimezones[tzid])) is not None:
        return custom
    return parsed.replace(tzinfo=timezone)


def in_zoneinfo(value: DueDate, timezone: ZoneInfo) -> DueDate:
    """``value`` as a ``Task`` holds it: a time in the object's own VTIMEZONE moves to ``timezone``, the household's."""
    if isinstance(value, datetime) and not isinstance(value.tzinfo, ZoneInfo):
        return value.astimezone(timezone)
    return value


# icalendar annotates these two returns in a way the type checker can't resolve
def _named_zone(tzid: str) -> tzinfo | None:
    """The zone for an IANA name, plain or vendor-prefixed, or a Windows zone name."""
    return TZP().timezone(tzid)  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]


def _custom_zone(vtimezone: Timezone) -> tzinfo:
    return vtimezone.to_tz(lookup_tzid=False)  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]


def _in_vtimezone(wall: datetime, vtimezone: Timezone) -> datetime | None:
    """``wall`` as ``vtimezone`` has it, or ``None`` if that is too broken to give it an offset."""
    try:
        there = wall.replace(tzinfo=_custom_zone(vtimezone))
        _ = there.utcoffset()
    except Exception:  # another client's VTIMEZONE can be broken in any way
        return None
    return there


def write_time(value: DueDate, timezone: ZoneInfo) -> tuple[str, ZonedTime | None]:
    """What follows a property name for ``value``, and the time in the zone it names, if it names one.

    ``timezone`` is the household's.
    """
    if not isinstance(value, datetime):
        return f';VALUE=DATE:{vDate(value).to_ical().decode()}', None
    zone = value.tzinfo if isinstance(value.tzinfo, ZoneInfo) else timezone
    # a zero offset is UTC, but a named zone that is at zero for part of the year is not
    is_utc = value.utcoffset() == timedelta(0) and not isinstance(value.tzinfo, ZoneInfo)
    if not is_utc and zone.key not in _UTC_KEYS:
        local = _wall_time(value.astimezone(zone))
        # not so in the second pass through the hour repeated when daylight saving ends
        if instant(read_time(local, zone.key, {}, timezone)) == instant(value):
            return f';TZID={zone.key}:{local}', ZonedTime(zone, value.astimezone(zone).replace(tzinfo=None))
    return write_utc(value), None


def as_read(value: DueDate | None, timezone: ZoneInfo) -> DueDate | None:
    """``value`` as it reads back once written, in the zone it is written in."""
    if not isinstance(value, datetime):
        return value
    zoned = write_time(value, timezone)[1]
    return value.astimezone(ZoneInfo('UTC') if zoned is None else zoned.zone)


def covers(vtimezone: Timezone, written: ZonedTime) -> bool:
    """Whether ``vtimezone`` puts ``written`` at the same instant as the zone it names."""
    there = _in_vtimezone(written.wall, vtimezone)
    return there is not None and there.utcoffset() == written.wall.replace(tzinfo=written.zone).utcoffset()


def make_vtimezone(zone: ZoneInfo, years: Sequence[int]) -> Timezone:
    """A VTIMEZONE for ``zone`` from 1970 to 2038, widened to take in ``years``, up to ``LAST_YEAR``."""
    first = min(Timezone.DEFAULT_FIRST_DATE, date(min(years), 1, 1))
    last = max(Timezone.DEFAULT_LAST_DATE, date(min(max(years), LAST_YEAR) + 1, 1, 1))
    # not `from_tzid`, which leaves a lookup cached for the whole process
    return Timezone.from_tzinfo(zone, zone.key, first, last)


def write_utc(value: datetime) -> str:
    """What follows a property name for ``value`` in UTC."""
    return f':{_wall_time(value.astimezone(UTC))}Z'


def _wall_time(value: datetime) -> str:
    return vDatetime(value.replace(tzinfo=None)).to_ical().decode()


def instant(value: object) -> object:
    """``value`` ready to compare: a time as how long after a fixed moment, anything else as it is.

    Plain ``==`` on times is wrong in the hour repeated when daylight saving ends, and another client's time at the
    end of the year 9999 has no UTC form.
    """
    return value - _EPOCH if isinstance(value, datetime) else value


def at_midnight(value: DueDate, timezone: ZoneInfo) -> datetime:
    """``value`` as a time, a day meaning its midnight in ``timezone``."""
    return value if isinstance(value, datetime) else datetime.combine(value, time(), timezone)
