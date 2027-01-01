"""The admin's member routes. The admin is the test member, ``dan``."""

import asyncio
from dataclasses import replace

import httpx2
import pytest
from fastapi.testclient import TestClient

from calcify.api import Context, attach
from calcify.app import app
from calcify.db import Identity
from tests.support.api import session_cookie, sign_in
from tests.support.event_stream import LIMIT_SECONDS, Event, EventStream, serving

SAM = Identity('sub-2', 'Sam')
ANA = Identity('sub-3', 'Ana')

ROUTES = [
    pytest.param('GET', '/api/members', None, id='list'),
    pytest.param('PATCH', '/api/members/sam', {'name': 'Samuel'}, id='rename'),
    pytest.param('DELETE', '/api/members/sam', None, id='remove'),
]
type Body = dict[str, str] | None


@pytest.fixture
def context(attached: Context) -> Context:
    """The app with ``dan`` as its admin."""
    context = replace(attached, admin='dan')
    attach(app, context)
    return context


def client_for(token: str) -> TestClient:
    return TestClient(app, headers=session_cookie(token))


@pytest.fixture
def admin(context: Context) -> TestClient:
    return client_for(sign_in(context))


@pytest.fixture
def sam(context: Context) -> TestClient:
    return client_for(sign_in(context, SAM))


@pytest.mark.parametrize(('method', 'path', 'body'), ROUTES)
def test_without_a_session_it_is_401(context: Context, method: str, path: str, body: Body):
    assert TestClient(app).request(method, path, json=body).status_code == 401


@pytest.mark.parametrize(('method', 'path', 'body'), ROUTES)
def test_with_a_dead_session_it_is_401(context: Context, dead_token: str, method: str, path: str, body: Body):
    assert client_for(dead_token).request(method, path, json=body).status_code == 401


@pytest.mark.parametrize(('method', 'path', 'body'), ROUTES)
def test_a_member_who_is_not_the_admin_gets_403(sam: TestClient, method: str, path: str, body: Body):
    assert sam.request(method, path, json=body).status_code == 403


@pytest.mark.parametrize('admin_id', [None, 'nobody'])
@pytest.mark.parametrize(('method', 'path', 'body'), ROUTES)
def test_with_no_admin_everyone_gets_403(attached: Context, admin_id: str | None, method: str, path: str, body: Body):
    attach(app, replace(attached, admin=admin_id))
    clients = [client_for(sign_in(attached)), client_for(sign_in(attached, SAM))]

    assert [client.request(method, path, json=body).status_code for client in clients] == [403, 403]


@pytest.mark.parametrize(
    ('method', 'path', 'body'),
    [
        ('PATCH', '/api/members/sam', {}),
        ('PATCH', '/api/members/nobody', {'name': 'Sam'}),
        ('DELETE', '/api/members/nobody', None),
    ],
)
def test_403_comes_before_what_else_is_wrong(sam: TestClient, method: str, path: str, body: Body):
    assert sam.request(method, path, json=body).status_code == 403


def test_401_comes_before_a_bad_body(context: Context):
    assert TestClient(app).patch('/api/members/sam', json={}).status_code == 401


def test_the_members_are_listed_by_id(context: Context):
    _ = sign_in(context, SAM)
    admin = client_for(sign_in(context))

    response = admin.get('/api/members')

    assert response.status_code == 200
    assert response.json() == [{'id': 'dan', 'name': 'Dan'}, {'id': 'sam', 'name': 'Sam'}]


def test_a_rename(admin: TestClient, sam: TestClient):
    response = admin.patch('/api/members/sam', json={'name': 'Samuel'})

    assert response.status_code == 200
    assert response.json() == {'id': 'sam', 'name': 'Samuel'}
    assert admin.get('/api/members').json()[1] == {'id': 'sam', 'name': 'Samuel'}
    assert sam.get('/api/me').json() == {'id': 'sam', 'name': 'Samuel', 'admin': False}


@pytest.mark.parametrize('member_id', ['sam', 'nobody'])
@pytest.mark.parametrize('body', [{}, {'name': ''}, {'name': 'Sam', 'id': 'sam'}])
@pytest.mark.usefixtures('sam')
def test_a_rename_takes_only_a_name(admin: TestClient, member_id: str, body: dict[str, str]):
    assert admin.patch(f'/api/members/{member_id}', json=body).status_code == 422


@pytest.mark.parametrize('member_id', ['nobody', 'Not an id!'])
@pytest.mark.parametrize(('method', 'body'), [('PATCH', {'name': 'Sam'}), ('DELETE', None)])
def test_an_id_that_names_nobody_is_404(admin: TestClient, member_id: str, method: str, body: Body):
    assert admin.request(method, f'/api/members/{member_id}', json=body).status_code == 404


def test_a_removal(admin: TestClient, sam: TestClient):
    response = admin.delete('/api/members/sam')

    assert response.status_code == 204
    assert response.content == b''
    assert [member['id'] for member in admin.get('/api/members').json()] == ['dan']
    assert sam.get('/api/me').status_code == 401
    assert admin.delete('/api/members/sam').status_code == 404
    assert admin.patch('/api/members/sam', json={'name': 'Sam'}).status_code == 404


def test_the_admin_cannot_be_removed(admin: TestClient):
    assert admin.delete('/api/members/dan').status_code == 409
    assert [member['id'] for member in admin.get('/api/members').json()] == ['dan']
    assert admin.get('/api/me').status_code == 200


def test_a_removed_member_comes_back_by_signing_in(context: Context, admin: TestClient, sam: TestClient):
    _ = admin.patch('/api/members/sam', json={'name': 'Samuel'}).raise_for_status()
    _ = admin.delete('/api/members/sam').raise_for_status()

    back = client_for(sign_in(context, SAM))

    assert back.get('/api/me').json() == {'id': 'sam', 'name': 'Samuel', 'admin': False}
    assert admin.get('/api/members').json() == [{'id': 'dan', 'name': 'Dan'}, {'id': 'sam', 'name': 'Samuel'}]
    assert sam.get('/api/me').status_code == 401


def test_a_rename_and_a_removal_reach_the_open_streams(context: Context):
    # Far above the limit, so that no stream ends on its keep-alive check.
    attach(app, replace(context, keep_alive_seconds=LIMIT_SECONDS * 6))
    tokens = sign_in(context), sign_in(context, SAM), sign_in(context, ANA)
    dan, sam, ana = (session_cookie(token) for token in tokens)
    renamed = {'id': 'sam', 'name': 'Samuel'}

    async def main():
        async with (
            serving(app) as url,
            httpx2.AsyncClient(base_url=url, trust_env=False) as client,
            client.stream('GET', '/api/events', headers=dan) as dans_response,
            client.stream('GET', '/api/events', headers=sam) as sams_response,
            client.stream('GET', '/api/events', headers=ana) as anas_response,
        ):
            dans, sams, anas = (EventStream(each) for each in (dans_response, sams_response, anas_response))
            for stream in (dans, sams, anas):
                assert (await stream.event()).name == 'snapshot'

            response = await client.patch('/api/members/sam', json={'name': 'Samuel'}, headers=dan)
            assert response.status_code == 200
            for stream in (dans, sams, anas):
                assert await stream.event() == Event('member.upserted', renamed)

            response = await client.delete('/api/members/sam', headers=dan)
            assert response.status_code == 204
            for stream in (dans, anas):
                assert await stream.event() == Event('member.removed', renamed)
            assert await sams.rest() == []

    asyncio.run(main())
