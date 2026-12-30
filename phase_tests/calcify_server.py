"""calcify, run as a subprocess. Whatever goes wrong with it is an `AssertionError`."""

import os
import sys
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path

from tests.support.process import STARTUP_TIMEOUT_SECONDS, answers, running_process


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
