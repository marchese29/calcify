from collections.abc import Iterator

import httpx2
import pytest

from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import dav_client


@pytest.fixture
def client(caldav_server: CalDavAccount) -> Iterator[httpx2.Client]:
    """Another client of the test's account."""
    with dav_client(caldav_server) as client:
        yield client
