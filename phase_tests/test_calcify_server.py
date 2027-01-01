"""The harness writes calcify's config file, and reports a calcify that doesn't start as a failed assertion that
names calcify.
"""

import sys
import tomllib
from pathlib import Path

import pytest

from phase_tests.calcify_server import running_calcify
from tests.support.calcify_config import write_config
from tests.support.caldav import CalDavAccount
from tests.support.identity_provider import IdentityProvider
from tests.support.process import free_port


@pytest.mark.parametrize(
    ('admin', 'exclude_lists', 'jmap_url'),
    [(None, [], None), ('dana', ['archive', 'old "stuff"'], 'http://127.0.0.1:8080/.well-known/jmap')],
    ids=['left out', 'given'],
)
def test_the_config_written_holds_what_was_given(
    tmp_path: Path, admin: str | None, exclude_lists: list[str], jmap_url: str | None
):
    config = tmp_path / 'calcify.toml'

    write_config(
        config,
        database=tmp_path / 'calcify.db',
        public_url='http://127.0.0.1:8000',
        caldav=CalDavAccount('http://127.0.0.1:5232/dav/', 'dana', 'pass "word" \\'),
        identity_provider=IdentityProvider('http://127.0.0.1:9000'),
        poll_interval_seconds=7,
        admin=admin,
        exclude_lists=exclude_lists,
        jmap_url=jmap_url,
    )

    assert tomllib.loads(config.read_text()) == {
        'database': str(tmp_path / 'calcify.db'),
        'public_url': 'http://127.0.0.1:8000',
        'timezone': 'America/Los_Angeles',
        'caldav': {
            'url': 'http://127.0.0.1:5232/dav/',
            'username': 'dana',
            'password': 'pass "word" \\',
            'exclude_lists': exclude_lists,
            'poll_interval_seconds': 7,
        }
        | ({} if jmap_url is None else {'jmap_url': jmap_url}),
        'oidc': {
            'issuer': 'http://127.0.0.1:9000',
            'client_id': 'calcify',
            'client_secret': 'test-client-secret',
        },
    } | ({} if admin is None else {'admin': admin})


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
