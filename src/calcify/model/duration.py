"""Lengths of time in calendar terms."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Self

_ISO_8601 = re.compile(r'([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?', re.ASCII)


@dataclass(frozen=True, slots=True)
class CalendarDuration:
    """Whole calendar days, held apart from elapsed hours, minutes and seconds.

    A day keeps the time of day, so across a clock change it lasts 23 or 25 hours. Both parts have the same sign.
    """

    days: int = 0
    seconds: int = 0

    def __post_init__(self):
        if self.days * self.seconds < 0:
            raise ValueError(f'the days and the time have opposite signs: {self.days}, {self.seconds}')

    @classmethod
    def parse(cls, text: str) -> Self:
        """An ISO 8601 duration without years, months or fractions, such as ``P1DT2H``."""
        match = _ISO_8601.fullmatch(text)
        if match is None or text.endswith(('P', 'T')):
            raise ValueError(f'not a duration: {text!r}')
        sign = -1 if match[1] == '-' else 1
        weeks, days, hours, minutes, seconds = (int(part or 0) for part in match.groups()[1:])
        return cls(sign * (7 * weeks + days), sign * (3600 * hours + 60 * minutes + seconds))

    def __str__(self) -> str:
        """The ISO 8601 form, which is also a valid iCalendar ``DURATION``."""
        hours, rest = divmod(abs(self.seconds), 3600)
        minutes, seconds = divmod(rest, 60)
        time = f'{hours}H' if hours else ''
        # iCalendar allows no gap between the units, so `1H30S` needs its `0M`
        time += f'{minutes}M' if minutes or (hours and seconds) else ''
        time += f'{seconds}S' if seconds else ''
        date = f'{abs(self.days)}D' if self.days else ''
        if not date and not time:
            return 'PT0S'
        return f'{"-" if self.is_negative else ""}P{date}{"T" if time else ""}{time}'

    def __neg__(self) -> Self:
        return type(self)(-self.days, -self.seconds)

    @property
    def is_negative(self) -> bool:
        return self.days < 0 or self.seconds < 0

    def after(self, moment: datetime) -> datetime:
        """The instant this long after ``moment``, in UTC. Days are counted on the calendar of ``moment``'s zone."""
        # adding no days would still forget which pass of a repeated hour `moment` is in
        shifted = moment + timedelta(days=self.days) if self.days else moment
        return shifted.astimezone(UTC) + timedelta(seconds=self.seconds)

    @classmethod
    def between(cls, earlier: datetime, later: datetime) -> Self:
        """The most whole days that fit, counted back from ``later`` on its zone's calendar, then the rest.

        ``earlier`` must not be after ``later``.
        """
        earlier = earlier.astimezone(UTC)
        days = (later.date() - earlier.astimezone(later.tzinfo).date()).days
        if cls(-days).after(later) < earlier:
            days -= 1
        return cls(days, (cls(-days).after(later) - earlier) // timedelta(seconds=1))
