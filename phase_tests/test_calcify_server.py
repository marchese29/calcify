"""The harness reports a calcify that doesn't start as a failed assertion that names calcify."""

import sys
from pathlib import Path

import pytest

from phase_tests.calcify_server import running_calcify
from tests.support.process import free_port


@pytest.mark.parametrize(
    ('script', 'timeout'),
    [('raise SystemExit("cannot start")', 30), ('import time; time.sleep(60)', 1)],
    ids=['exits early', 'never answers'],
)
def test_calcify_that_does_not_start_is_a_failed_assertion(tmp_path: Path, script: str, timeout: float):
    url = f'http://127.0.0.1:{free_port()}/'

    with pytest.raises(AssertionError, match='calcify did not answer'):
        with running_calcify([sys.executable, '-c', script], url, tmp_path / 'calcify.toml', timeout):
            pass
