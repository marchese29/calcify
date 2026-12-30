"""Radicale, run as a subprocess of the test run."""

import secrets
import subprocess
import sys
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from tests.support.caldav import CalDavAccount, free_port, wait_until_answering

STOP_TIMEOUT_SECONDS = 10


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


@contextmanager
def radicale_process(config: Path, url: str) -> Generator[subprocess.Popen[bytes]]:
    """Run Radicale with `config` until the block ends. `url` is where the config says it listens."""
    log = config.with_name('radicale.log')
    with log.open('wb') as output:
        process = subprocess.Popen(
            [sys.executable, '-m', 'radicale', '--config', str(config)], stdout=output, stderr=subprocess.STDOUT
        )
        try:
            wait_until_answering(
                url, 'Radicale', lambda: log.read_text(errors='replace'), lambda: process.poll() is None
            )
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
