"""Servers that the tests run as subprocesses."""

import socket
import subprocess
import time
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path

import httpx2

STARTUP_TIMEOUT_SECONDS = 30
STOP_TIMEOUT_SECONDS = 10


@contextmanager
def running_process(
    command: Sequence[str], log: Path, env: Mapping[str, str] | None = None
) -> Generator[subprocess.Popen[bytes]]:
    """Run `command` until the block ends, writing what it prints to `log`."""
    with log.open('wb') as output:
        process = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT, env=env)
        try:
            yield process
        finally:
            process.terminate()
            try:
                _ = process.wait(STOP_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                process.kill()
                _ = process.wait()


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


@contextmanager
def held_port() -> Generator[int]:
    """A free port that no one else is given until the block ends. A server can still listen on it by number."""
    with socket.socket() as sock:
        # Lets a server that sets this too, as asyncio's do, bind the port as well.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(('127.0.0.1', 0))
        yield sock.getsockname()[1]


def answers(url: str, running: Callable[[], bool], timeout: float = STARTUP_TIMEOUT_SECONDS) -> bool:
    """Wait for any HTTP answer from `url`. False when none comes in time, or once `running` returns false."""
    deadline = time.monotonic() + timeout
    while running() and (left := deadline - time.monotonic()) > 0:
        try:
            _ = httpx2.get(url, timeout=min(left, 5), trust_env=False)
            return True
        except httpx2.TransportError:
            time.sleep(0.05)
    return False
