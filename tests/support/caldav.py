"""What every test CalDAV server shares."""

from collections.abc import Callable
from dataclasses import dataclass, field

from tests.support.process import answers


class CalDavServerError(Exception):
    """The test server could not be set up, or refused a test's request. A broken harness, never a failed assertion."""


@dataclass(frozen=True)
class CalDavAccount:
    url: str  # where discovery starts, not the calendar home
    username: str
    password: str = field(repr=False)


def wait_until_answering(url: str, server: str, output: Callable[[], str], running: Callable[[], bool]):
    """Wait for any HTTP answer from `url`. `server` and `output` go in the error when none comes.

    The wait stops as soon as `running` returns false.
    """
    if not answers(url, running):
        raise CalDavServerError(f'{server} did not answer at {url}. Its output:\n{output()}')
