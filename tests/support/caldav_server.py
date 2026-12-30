"""A real CalDAV server for tests: Radicale, run as a subprocess."""

from collections.abc import Callable, Iterator

import pytest

from tests.support.caldav import CalDavAccount
from tests.support.radicale import RadicaleServer, radicale_server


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
