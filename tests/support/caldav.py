"""What every test CalDAV server shares."""

import socket
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx2

STARTUP_TIMEOUT_SECONDS = 30


class CalDavServerError(Exception):
    """The test server could not be set up. A broken harness, never a failed assertion."""


@dataclass(frozen=True)
class CalDavAccount:
    url: str  # where discovery starts, not the calendar home
    username: str
    password: str = field(repr=False)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def wait_until_answering(url: str, server: str, output: Callable[[], str], running: Callable[[], bool]):
    """Wait for any HTTP answer from `url`. `server` and `output` go in the error when none comes.

    The wait stops as soon as `running` returns false.
    """
    deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
    while running() and time.monotonic() < deadline:
        try:
            _ = httpx2.get(url, trust_env=False)
            return
        except httpx2.TransportError:
            time.sleep(0.05)
    raise CalDavServerError(f'{server} did not answer at {url}. Its output:\n{output()}')
