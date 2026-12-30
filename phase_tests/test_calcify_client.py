"""The harness's requests to calcify, seen as they would arrive."""

import asyncio
import json
from collections.abc import AsyncIterator

import httpx2
import pytest

from phase_tests.calcify_client import Event, next_event, request


def test_a_request_sends_a_body_as_json_only_when_given_one():
    received: list[httpx2.Request] = []

    def answer(sent: httpx2.Request) -> httpx2.Response:
        received.append(sent)
        return httpx2.Response(204)

    async def send():
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(answer), base_url='http://calcify') as client:
            _ = await request(client, 'PATCH', '/thing', body={'assignee': None})
            _ = await request(client, 'POST', '/thing')

    asyncio.run(send())

    with_body, without_body = received
    assert with_body.headers['content-type'] == 'application/json'
    assert json.loads(with_body.content) == {'assignee': None}
    assert 'content-type' not in without_body.headers
    assert without_body.content == b''


def test_an_event_that_misses_its_deadline_is_calcifys_failure():
    async def silent() -> AsyncIterator[Event]:
        await asyncio.sleep(60)
        yield Event('too.late', {})

    async def wait():
        _ = await next_event(silent(), within=0.01)

    with pytest.raises(AssertionError):
        asyncio.run(wait())
