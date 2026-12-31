"""calcify, run as a subprocess. Whatever goes wrong with it is an `AssertionError`."""

import json
import os
import sys
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path

from tests.support.caldav import CalDavAccount
from tests.support.identity_provider import IdentityProvider
from tests.support.process import STARTUP_TIMEOUT_SECONDS, answers, running_process


def write_config(
    config: Path,
    *,
    database: Path,
    public_url: str,
    caldav: CalDavAccount,
    identity_provider: IdentityProvider,
    poll_interval_seconds: int,
    admin: str | None = None,
    exclude_lists: Sequence[str] = (),
    jmap_url: str | None = None,
):
    """Write calcify's config file to `config`."""
    admin_line = '' if admin is None else f'admin = {json.dumps(admin)}'
    jmap_line = '' if jmap_url is None else f'jmap_url = {json.dumps(jmap_url)}'
    # A JSON string or list of strings is written the same way in TOML.
    _ = config.write_text(f"""\
database = {json.dumps(str(database))}
public_url = {json.dumps(public_url)}
timezone = "America/Los_Angeles"
{admin_line}

[caldav]
url = {json.dumps(caldav.url)}
username = {json.dumps(caldav.username)}
password = {json.dumps(caldav.password)}
exclude_lists = {json.dumps(list(exclude_lists))}
poll_interval_seconds = {poll_interval_seconds}
{jmap_line}

[oidc]
issuer = {json.dumps(identity_provider.issuer)}
client_id = {json.dumps(identity_provider.client_id)}
client_secret = {json.dumps(identity_provider.client_secret)}
""")


def calcify_command(port: int) -> list[str]:
    return [sys.executable, '-m', 'uvicorn', 'calcify.app:app', '--host', '127.0.0.1', '--port', str(port)]


@contextmanager
def running_calcify(
    command: Sequence[str], url: str, config: Path, timeout: float = STARTUP_TIMEOUT_SECONDS
) -> Generator[None]:
    """Run `command` with `config` until the block ends, once it answers at `url`. Its output is printed at the end."""
    log = config.with_name('calcify.log')
    env = {**os.environ, 'CALCIFY_CONFIG': str(config)}
    try:
        with running_process(command, log, env) as process:
            if not answers(url, lambda: process.poll() is None, timeout):
                raise AssertionError(f'calcify did not answer at {url}')
            yield
    finally:
        print(f'calcify said:\n{log.read_text(errors="replace")}')
