"""A real CalDAV server for tests: Radicale, run as a subprocess."""

import secrets
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import httpx2
import pytest

STARTUP_TIMEOUT_SECONDS = 30
STOP_TIMEOUT_SECONDS = 10


class CalDavServerError(Exception):
    """The test server could not be set up. A broken harness, never a failed assertion."""


@dataclass(frozen=True)
class CalDavAccount:
    url: str  # where discovery starts, not the calendar home
    username: str
    password: str = field(repr=False)


@dataclass(frozen=True)
class RadicaleServer:
    url: str
    users: Path
    process: subprocess.Popen[bytes]

    def add_account(self) -> CalDavAccount:
        account = CalDavAccount(self.url, f'user-{secrets.token_hex(4)}', secrets.token_hex(16))
        with self.users.open('a') as users:
            _ = users.write(f'{account.username}:{account.password}\n')
        return account


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def _wait_until_answering(process: subprocess.Popen[bytes], url: str, log: Path) -> None:
    deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
    while process.poll() is None and time.monotonic() < deadline:
        try:
            _ = httpx2.get(url, trust_env=False)
            return
        except httpx2.TransportError:
            time.sleep(0.05)
    raise CalDavServerError(f'Radicale did not answer at {url}. Its output:\n{log.read_text(errors="replace")}')


@contextmanager
def radicale_process(config: Path, url: str) -> Generator[subprocess.Popen[bytes]]:
    """Run Radicale with `config` until the block ends. `url` is where the config says it listens."""
    log = config.with_name('radicale.log')
    with log.open('wb') as output:
        process = subprocess.Popen(
            [sys.executable, '-m', 'radicale', '--config', str(config)], stdout=output, stderr=subprocess.STDOUT
        )
        try:
            _wait_until_answering(process, url, log)
            yield process
        finally:
            process.terminate()
            try:
                _ = process.wait(STOP_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                process.kill()
                _ = process.wait()


@contextmanager
def radicale_server(directory: Path) -> Generator[RadicaleServer]:
    """Run Radicale on a free local port, keeping its config, users and data in `directory`."""
    port = free_port()
    url = f'http://127.0.0.1:{port}/'
    users = directory / 'users'
    users.touch()
    config = directory / 'config'
    _ = config.write_text(f"""\
[server]
hosts = 127.0.0.1:{port}

[auth]
type = htpasswd
htpasswd_filename = {users}
htpasswd_encryption = plain
delay = 0

[storage]
filesystem_folder = {directory / 'data'}
""")
    with radicale_process(config, url) as process:
        yield RadicaleServer(url, users, process)


@pytest.fixture(scope='session')
def _radicale(tmp_path_factory: pytest.TempPathFactory) -> Iterator[RadicaleServer]:
    with radicale_server(tmp_path_factory.mktemp('radicale')) as server:
        yield server


@pytest.fixture(scope='session')
def new_caldav_account(_radicale: RadicaleServer) -> Callable[[], CalDavAccount]:
    """For a test that needs more than one account."""
    return _radicale.add_account


@pytest.fixture
def caldav_server(new_caldav_account: Callable[[], CalDavAccount]) -> CalDavAccount:
    """An account of the test's own, with no task lists."""
    return new_caldav_account()
