"""calcify run as a subprocess under uvicorn: its config, and what a test reads of it while it runs."""

import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Generator
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx2

from calcify.db import Database, Identity
from tests.support.api import session_cookie
from tests.support.caldav import CalDavAccount
from tests.support.process import answers, running_process
from tests.support.stand_in import Proxy

CLIENT_SECRET = 'oidc-hunter2'
LIMIT_SECONDS = 30
"""How long to wait for anything that should happen."""


@dataclass(frozen=True)
class Settings:
    """What goes in a test's config file."""

    database: Path
    public_url: str
    caldav: CalDavAccount
    timezone: str = 'America/Los_Angeles'
    poll_interval_seconds: int = 1
    jmap_url: str | None = None
    only_lists: tuple[str, ...] = ()

    def write(self, path: Path, extra: str = '') -> Path:
        # A JSON string, or array of strings, is written the same way in TOML.
        jmap_line = '' if self.jmap_url is None else f'jmap_url = {json.dumps(self.jmap_url)}'
        only_line = f'only_lists = {json.dumps(self.only_lists)}' if self.only_lists else ''
        _ = path.write_text(f"""\
database = {json.dumps(str(self.database))}
public_url = "{self.public_url}"
timezone = "{self.timezone}"
{extra}
[caldav]
url = {json.dumps(self.caldav.url)}
username = {json.dumps(self.caldav.username)}
password = {json.dumps(self.caldav.password)}
poll_interval_seconds = {self.poll_interval_seconds}
{jmap_line}
{only_line}

[oidc]
issuer = "http://127.0.0.1:1"
client_id = "calcify"
client_secret = "{CLIENT_SECRET}"
""")
        return path


def behind(proxy: Proxy, settings: Settings) -> Settings:
    url = urljoin(proxy.url, urlsplit(settings.caldav.url).path)
    return replace(settings, caldav=replace(settings.caldav, url=url))


@contextmanager
def calcify_process(port: int, config: str | None, log: Path) -> Generator[subprocess.Popen[bytes]]:
    """calcify under uvicorn, with ``CALCIFY_CONFIG`` set to ``config``, or unset for None."""
    env = {name: value for name, value in os.environ.items() if name != 'CALCIFY_CONFIG'}
    if config is not None:
        env['CALCIFY_CONFIG'] = config
    command = [sys.executable, '-m', 'uvicorn', 'calcify.app:app', '--host', '127.0.0.1', '--port', str(port)]
    with running_process(command, log, env) as process:
        yield process


def serves(port: int, process: subprocess.Popen[bytes]) -> bool:
    return answers(f'http://127.0.0.1:{port}/', lambda: process.poll() is None)


def failed_start(port: int, config: str | None, log: Path) -> str:
    """The output of a calcify that must give up without ever answering."""
    with calcify_process(port, config, log) as process:
        assert not serves(port, process)
        assert process.wait(LIMIT_SECONDS) != 0
    return log.read_text()


STOP_LIMIT_SECONDS = 10
"""How long calcify may take to stop: well under the 30 seconds that a CalDAV request may take."""


def stops(process: subprocess.Popen[bytes], stop_signal: signal.Signals) -> int:
    """Signals calcify and returns its exit status. Fails if it doesn't end by itself."""
    process.send_signal(stop_signal)
    return process.wait(STOP_LIMIT_SECONDS)


def eventually(condition: Callable[[], bool], seconds: float = LIMIT_SECONDS):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.05)


def sign_in(settings: Settings) -> str:
    """Signs a member in straight into the database of a running calcify."""
    with closing(Database(settings.database)) as database:
        return database.sign_in(Identity('sub-1', 'Dan')).token


def snapshot(settings: Settings, token: str) -> Any:
    """The data of the first event of a new connection."""
    url = f'{settings.public_url}/api/events'
    with httpx2.stream('GET', url, headers=session_cookie(token), trust_env=False, timeout=10) as response:
        data = next(line for line in response.iter_lines() if line.startswith('data: '))
    return json.loads(data.removeprefix('data: '))


def snapshot_titles(settings: Settings, token: str) -> dict[str, str]:
    """The title of each task, by UID, in a new snapshot."""
    return {task['uid']: task['summary'] for task in snapshot(settings, token)['tasks']}


def snapshot_uids(settings: Settings, token: str) -> set[str]:
    return set(snapshot_titles(settings, token))


def checkpoint(settings: Settings) -> datetime | None:
    with closing(Database(settings.database)) as database:
        return database.load_checkpoint()


def wait_for_checkpoint_after(settings: Settings, at: datetime | None = None):
    """Waits until the reactor has handled a whole sync that began after ``at``, or after this call."""
    at = at or datetime.now(UTC)
    eventually(lambda: (saved := checkpoint(settings)) is not None and saved > at)
