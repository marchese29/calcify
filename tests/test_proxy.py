"""The ``Proxy`` that other tests put between calcify and the CalDAV server, as far as deletes go."""

from urllib.parse import urljoin, urlsplit

import httpx2
import pytest

from tests.support.account import put_task
from tests.support.caldav_client import etag, make_calendar
from tests.support.stand_in import DROPPED, Proxy, Reply, Request


@pytest.fixture
def task_url(dav: httpx2.Client) -> str:
    """The URL of a task on the real server."""
    url = f'{make_calendar(dav, "chores")}water.ics'
    put_task(dav, url, 'water')
    return url


@pytest.fixture
def proxied_url(proxy: Proxy, task_url: str) -> str:
    """The same task's URL through ``proxy``."""
    return urljoin(proxy.url, urlsplit(task_url).path)


def test_a_delete_keeps_its_condition(dav: httpx2.Client, task_url: str, proxied_url: str):
    stale = etag(dav, task_url)
    put_task(dav, task_url, 'water', 'SUMMARY:Theirs')

    assert dav.delete(proxied_url, headers={'If-Match': stale}).status_code == 412
    assert dav.get(task_url).status_code == 200

    assert dav.delete(proxied_url, headers={'If-Match': etag(dav, task_url)}).is_success
    assert dav.get(task_url).status_code == 404


def test_a_delete_can_be_passed_on_and_left_unanswered(
    dav: httpx2.Client, proxy: Proxy, task_url: str, proxied_url: str
):
    seen: list[tuple[str, str]] = []

    def withhold(request: Request) -> Reply:
        seen.append((request.method, request.path))
        _ = proxy.forward(request)
        return DROPPED

    proxy.intercept = withhold

    with pytest.raises(httpx2.RemoteProtocolError):
        _ = dav.delete(proxied_url)

    assert seen == [('DELETE', urlsplit(task_url).path)]
    assert dav.get(task_url).status_code == 404
