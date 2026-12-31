"""The `--caldav-server` option and the fixtures that give tests an account on that server."""

from collections.abc import Callable, Iterator

import pytest

from tests.support.caldav import CalDavAccount
from tests.support.radicale import RadicaleServer, radicale_server
from tests.support.stalwart import StalwartServer, stalwart_server


def pytest_addoption(parser: pytest.Parser):
    parser.addoption(
        '--caldav-server',
        choices=('radicale', 'stalwart'),
        default='radicale',
        help='the CalDAV server that tests run against (stalwart needs Docker)',
    )


@pytest.fixture
def stalwart_only(request: pytest.FixtureRequest):
    """Skips a test of what only Stalwart has."""
    if request.config.getoption('--caldav-server') != 'stalwart':
        pytest.skip('needs Stalwart')


@pytest.fixture(scope='session')
def _server(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[RadicaleServer | StalwartServer]:
    if request.config.getoption('--caldav-server') == 'stalwart':
        running = stalwart_server()
    else:
        running = radicale_server(tmp_path_factory.mktemp('radicale'))
    with running as server:
        yield server


@pytest.fixture(scope='session')
def new_caldav_account(_server: RadicaleServer | StalwartServer) -> Callable[[], CalDavAccount]:
    """For a test that needs more than one account."""
    return _server.add_account


@pytest.fixture
def caldav_server(new_caldav_account: Callable[[], CalDavAccount]) -> CalDavAccount:
    """An account of the test's own, with no task lists."""
    return new_caldav_account()
