"""The server's clock: the real one, or for tests one that starts at a pinned day."""

import time
from collections.abc import Callable
from datetime import date, datetime
from datetime import time as TimeOfDay
from zoneinfo import ZoneInfo

# When this process loaded the module, so that an app started twice in one process keeps one clock.
_STARTED = time.monotonic()


def _since_start() -> float:
    return time.monotonic() - _STARTED


def pinned_clock(
    today: date, timezone: ZoneInfo, *, elapsed: Callable[[], float] = _since_start
) -> Callable[[], float]:
    """Seconds since the epoch, starting from noon of ``today`` in ``timezone``.

    It runs on, so that two things done in turn don't get the same time.
    """
    noon = datetime.combine(today, TimeOfDay(12), timezone).timestamp()

    def clock() -> float:
        return noon + elapsed()

    return clock
