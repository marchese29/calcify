"""``GET /auth/login`` and the OIDC callback, against the test identity provider and a stub."""

import logging
import re
import sqlite3
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx2
import pytest
from fastapi.testclient import TestClient

from calcify.api import Context, attach
from calcify.app import app
from calcify.model.config import OidcConfig
from calcify.model.tasks import Member
from tests.support.identity_provider import DANA, SAM, IdentityProvider, Person
from tests.support.process import free_port
from tests.support.stub_provider import CODE, DISCOVERY, HTML, Answer, StubProvider, json_answer

CLIENT_SECRET = 'test-client-secret'
SIGNED_IN = (302, '/')
FAILED = (302, '/sign-in-failed.html')


def _use_provider(context: Context, issuer: str) -> Context:
    """Attach ``context`` again, signing in through the provider at ``issuer``."""
    context = replace(context, oidc=OidcConfig(issuer, 'calcify', CLIENT_SECRET))
    attach(app, context)
    return context


def _browser(context: Context) -> TestClient:
    """A client at calcify's own address, so it returns ``Secure`` cookies as a browser would."""
    return TestClient(app, base_url=context.public_url, follow_redirects=False)


def _redirect(response: httpx2.Response) -> tuple[int, str]:
    return response.status_code, response.headers['location']


def _login(client: TestClient) -> str:
    """Start a sign-in and give the authorization URL."""
    response = client.get('/auth/login')
    assert response.status_code == 302, response.text
    assert _redirect(response) != FAILED
    return response.headers['location']


def _query(url: str) -> dict[str, str]:
    return {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()}


def _rows(tmp_path: Path) -> tuple[int, int]:
    """How many members and sessions there are."""
    with closing(sqlite3.connect(tmp_path / 'calcify.db')) as connection:
        members, sessions = connection.execute(
            'SELECT (SELECT count(*) FROM members), (SELECT count(*) FROM sessions)'
        ).fetchone()
    return members, sessions


def _attributes(set_cookie: str) -> set[str]:
    return {attribute.lower() for attribute in set_cookie.split('; ')[1:]}


def _set_cookie(response: httpx2.Response, name: str) -> str | None:
    return next((c for c in response.headers.get_list('set-cookie') if c.startswith(f'{name}=')), None)


# Through the test identity provider.


@pytest.fixture
def provided(attached: Context, identity_provider: IdentityProvider) -> Context:
    return _use_provider(attached, identity_provider.issuer)


def _sign_in(client: TestClient, provider: IdentityProvider, person: Person = DANA) -> httpx2.Response:
    return client.get(provider.authorize(_login(client), person).headers['location'])


def test_a_sign_in_ends_in_a_session(provided: Context, identity_provider: IdentityProvider):
    client = _browser(provided)

    response = _sign_in(client, identity_provider)

    assert _redirect(response) == SIGNED_IN
    session = _set_cookie(response, 'calcify_session')
    assert session is not None
    assert {'httponly', 'samesite=strict', 'path=/', 'secure', 'max-age=7776000'} == _attributes(session)
    me = client.get('/api/me').json()
    assert me['name'] == DANA.name
    assert re.fullmatch('[a-z0-9-]+', me['id'])


def _sign_in_asking_for(client: TestClient, provider: IdentityProvider, return_to: str) -> httpx2.Response:
    login = client.get('/auth/login', params={'return_to': return_to})
    return client.get(provider.authorize(login.headers['location']).headers['location'])


@pytest.mark.parametrize('path', ['/', '/admin', '/chores/take.out.the%20bins', f'/{"a" * 999}'])
def test_a_sign_in_returns_to_the_path_it_started_from(
    provided: Context, identity_provider: IdentityProvider, path: str
):
    client = _browser(provided)

    response = _sign_in_asking_for(client, identity_provider, path)

    assert _redirect(response) == (302, path)
    assert _set_cookie(response, 'calcify_session') is not None


NOT_PLAIN_PATHS = {
    'empty': '',
    'relative': 'admin',
    'another-host': 'https://elsewhere.example/admin',
    'scheme': 'javascript:alert(1)',
    'no-scheme': '//elsewhere.example',
    'backslash': '/\\elsewhere.example',
    'tab': '/\t/elsewhere.example',
    'newline': '/admin\n',
    'query': '/admin?next=1',
    'fragment': '/admin#top',
    'not-ascii': '/caf\u00e9',
    'too-long': f'/{"a" * 1000}',
}


@pytest.mark.parametrize('return_to', NOT_PLAIN_PATHS.values(), ids=NOT_PLAIN_PATHS)
def test_a_return_path_that_is_not_a_plain_path_is_ignored(
    provided: Context, identity_provider: IdentityProvider, return_to: str
):
    client = _browser(provided)

    assert _redirect(_sign_in_asking_for(client, identity_provider, return_to)) == SIGNED_IN


def test_a_return_path_changed_in_the_cookie_is_ignored(provided: Context, identity_provider: IdentityProvider):
    client = _browser(provided)
    callback = identity_provider.authorize(_login(client)).headers['location']
    state, nonce, verifier, _ = client.cookies['calcify_sign_in'].split('.')
    client.cookies.clear()
    client.cookies.set('calcify_sign_in', f'{state}.{nonce}.{verifier}.%2F%2Felsewhere.example')

    assert _redirect(client.get(callback)) == SIGNED_IN


def test_login_redirects_to_the_provider(provided: Context, identity_provider: IdentityProvider):
    first = _login(_browser(provided))
    second = _browser(provided).get('/auth/login', headers={'Host': 'elsewhere.example'}).headers['location']

    assert first.startswith(f'{identity_provider.issuer}/oauth2/authorize?')
    query, other = _query(first), _query(second)
    assert query['response_type'] == 'code'
    assert query['client_id'] == 'calcify'
    assert query['scope'] == 'openid profile'
    assert query['code_challenge_method'] == 'S256'
    assert query['code_challenge']
    assert query['redirect_uri'] == other['redirect_uri'] == 'https://calcify.example/auth/oidc/callback'
    assert query['state'] != other['state']
    assert query['nonce'] != other['nonce']


@pytest.mark.parametrize(
    ('public_url', 'secure'), [('https://calcify.example', {'secure'}), ('http://calcify.example', set[str]())]
)
def test_the_sign_in_cookie_is_set_and_then_cleared(
    provided: Context, identity_provider: IdentityProvider, secure: set[str]
):
    client = _browser(provided)
    shared = {'httponly', 'samesite=lax', 'path=/auth/oidc/callback'} | secure

    login = client.get('/auth/login')
    callback = client.get(identity_provider.authorize(login.headers['location']).headers['location'])

    assert _attributes(login.headers['set-cookie']) == shared | {'max-age=600'}
    cleared = _set_cookie(callback, 'calcify_sign_in')
    assert cleared is not None
    assert cleared.startswith('calcify_sign_in="";')
    assert _attributes(cleared) == shared | {'max-age=0'}


def test_a_wrong_state_leaves_the_sign_in_usable_once(provided: Context, identity_provider: IdentityProvider):
    client = _browser(provided)
    callback = identity_provider.authorize(_login(client)).headers['location']

    stray = client.get('/auth/oidc/callback', params={'code': 'c0de', 'state': 'st4te'})

    assert _redirect(stray) == FAILED
    assert 'set-cookie' not in stray.headers
    assert _redirect(client.get(callback)) == SIGNED_IN
    assert _redirect(client.get(callback)) == FAILED


def test_a_failed_callback_leaves_a_live_session(provided: Context, identity_provider: IdentityProvider):
    client = _browser(provided)
    assert _redirect(_sign_in(client, identity_provider)) == SIGNED_IN
    state = _query(_login(client))['state']

    response = client.get('/auth/oidc/callback', params={'error': 'access_denied', 'state': state})

    assert _redirect(response) == FAILED
    assert _set_cookie(response, 'calcify_session') is None
    assert client.get('/api/me').status_code == 200


def test_each_user_is_one_member(provided: Context, identity_provider: IdentityProvider):
    ids: list[str] = []
    for person in (DANA, DANA, SAM):
        client = _browser(provided)
        assert _redirect(_sign_in(client, identity_provider, person)) == SIGNED_IN
        ids.append(client.get('/api/me').json()['id'])

    assert ids == [DANA.preferred_username, DANA.preferred_username, SAM.preferred_username]
    assert len(provided.database.members()) == 2


@pytest.mark.parametrize('slash', ['issuer', 'public_url'])
def test_a_trailing_slash_in_the_config(attached: Context, identity_provider: IdentityProvider, slash: str):
    issuer = identity_provider.issuer
    if slash == 'issuer':
        context = _use_provider(attached, f'{issuer}/')
    else:
        context = _use_provider(replace(attached, public_url=f'{attached.public_url}/'), issuer)
    client = _browser(context)

    url = _login(client)

    assert urlsplit(_query(url)['redirect_uri']).path == '/auth/oidc/callback'
    assert _redirect(client.get(identity_provider.authorize(url).headers['location'])) == SIGNED_IN


# Through the stub, which can also get things wrong.


@pytest.fixture
def stub() -> Iterator[StubProvider]:
    provider = StubProvider()
    yield provider
    provider.stop()


@pytest.fixture
def stubbed(attached: Context, stub: StubProvider) -> Context:
    return _use_provider(attached, stub.issuer)


@dataclass(frozen=True)
class Claims:
    id: str
    id_token: Mapping[str, object]
    userinfo: Mapping[str, object]
    member: Member
    advertise_userinfo: bool = True


DAN = {'name': 'Dan Marchese', 'preferred_username': 'dan'}
OTHER = {'name': 'Someone Else', 'preferred_username': 'else'}

CLAIMS = [
    Claims('only-userinfo-has-them', {}, DAN, Member('dan', 'Dan Marchese')),
    Claims('only-the-id-token-has-them', DAN, {}, Member('dan', 'Dan Marchese')),
    Claims('userinfo-name-blank', DAN, {'name': '  '}, Member('dan', 'Dan Marchese')),
    Claims('userinfo-name-not-a-string', DAN, {'name': ['Dan']}, Member('dan', 'Dan Marchese')),
    Claims('userinfo-wins', OTHER, DAN, Member('dan', 'Dan Marchese')),
    Claims('each-on-its-own', {'preferred_username': 'dan'}, {'name': 'Dana'}, Member('dan', 'Dana')),
    Claims('no-userinfo-endpoint', DAN, OTHER, Member('dan', 'Dan Marchese'), advertise_userinfo=False),
]


@pytest.mark.parametrize('claims', CLAIMS, ids=[c.id for c in CLAIMS])
def test_name_and_username_come_from_userinfo_or_the_id_token(stubbed: Context, stub: StubProvider, claims: Claims):
    stub.id_token_claims = {'sub': 'sub-1', **claims.id_token}
    stub.userinfo = {'sub': 'sub-1', **claims.userinfo}
    if not claims.advertise_userinfo:
        discovery = stub.discovery()
        del discovery['userinfo_endpoint']
        stub.answers[DISCOVERY] = json_answer(discovery)
    client = _browser(stubbed)

    assert _redirect(client.get(stub.authorize(_login(client)))) == SIGNED_IN

    assert stubbed.database.members() == (claims.member,)


type Sabotage = Callable[[StubProvider, TestClient, dict[str, str]], None]
"""Spoil a sign-in after login, by changing the provider, the browser or the callback's query."""


def _answer(path: str, answer: Answer) -> Sabotage:
    def sabotage(stub: StubProvider, client: TestClient, query: dict[str, str]):
        stub.answers[path] = answer

    return sabotage


def _userinfo(claims: Mapping[str, object]) -> Sabotage:
    def sabotage(stub: StubProvider, client: TestClient, query: dict[str, str]):
        stub.userinfo = claims

    return sabotage


def _no_cookie(stub: StubProvider, client: TestClient, query: dict[str, str]):
    client.cookies.clear()


def _unreadable_cookie(stub: StubProvider, client: TestClient, query: dict[str, str]):
    client.cookies.clear()
    client.cookies.set('calcify_sign_in', 'unreadable')


def _empty_cookie_parts(stub: StubProvider, client: TestClient, query: dict[str, str]):
    client.cookies.clear()
    client.cookies.set('calcify_sign_in', '...')
    query['state'] = ''


def _blank_sub(stub: StubProvider, client: TestClient, query: dict[str, str]):
    stub.id_token_claims = {'sub': ''}
    stub.userinfo = {'sub': ''}


def _no_state(stub: StubProvider, client: TestClient, query: dict[str, str]):
    del query['state']


def _wrong_state(stub: StubProvider, client: TestClient, query: dict[str, str]):
    query['state'] = 'st4te'


def _no_code(stub: StubProvider, client: TestClient, query: dict[str, str]):
    del query['code']


def _made_up_code(stub: StubProvider, client: TestClient, query: dict[str, str]):
    query['code'] = 'made-up-code'


def _access_denied(stub: StubProvider, client: TestClient, query: dict[str, str]):
    code = query.pop('code')
    query.update(error='access_denied', error_description=f'refused {code}')


def _code_in_error(stub: StubProvider, client: TestClient, query: dict[str, str]):
    code = query.pop('code')
    query['error'] = f'refused {code}'


def _other_nonce(stub: StubProvider, client: TestClient, query: dict[str, str]):
    stub.nonce = 'another-nonce'


def _unreachable(stub: StubProvider, client: TestClient, query: dict[str, str]):
    stub.stop()


@dataclass(frozen=True)
class Refusal:
    id: str
    sabotage: Sabotage
    step: str
    """What the log names."""


ACCESS_TOKEN = 'stub-access-token'
NO_ID_TOKEN = json_answer({'access_token': ACCESS_TOKEN, 'token_type': 'Bearer'})

REFUSALS = [
    Refusal('no-state', _no_state, 'state'),
    Refusal('wrong-state', _wrong_state, 'state'),
    Refusal('no-cookie', _no_cookie, 'cookie'),
    Refusal('unreadable-cookie', _unreadable_cookie, 'cookie'),
    Refusal('empty-cookie-parts', _empty_cookie_parts, 'cookie'),
    Refusal('no-code', _no_code, 'code'),
    Refusal('made-up-code', _made_up_code, 'token'),
    Refusal('access-denied', _access_denied, 'authorization'),
    Refusal('other-nonce', _other_nonce, 'id token'),
    Refusal('unreachable', _unreachable, 'discovery'),
    Refusal('token-html', _answer('/token', HTML), 'token'),
    Refusal('no-id-token', _answer('/token', NO_ID_TOKEN), 'id token'),
    Refusal('empty-key-set', _answer('/jwks', json_answer({})), 'id token'),
    Refusal('userinfo-html', _answer('/userinfo', HTML), 'userinfo'),
    Refusal('userinfo-error', _answer('/userinfo', json_answer({}, 500)), 'userinfo'),
    Refusal('userinfo-other-sub', _userinfo({'sub': 'sub-2', 'name': 'Sam'}), 'userinfo'),
    Refusal('userinfo-no-sub', _userinfo({'name': 'Sam'}), 'userinfo'),
    Refusal('blank-sub', _blank_sub, 'claims'),
    Refusal('unstorable-name', _userinfo({'sub': 'sub-1', 'name': 'D\ud800'}), 'claims'),
    Refusal('unstorable-username', _userinfo({'sub': 'sub-1', 'preferred_username': 'd\ud800'}), 'claims'),
    Refusal('token-error-echoes-code', _answer('/token', json_answer({'error': f'bad {CODE}'}, 400)), 'token'),
    Refusal('token-error-not-a-string', _answer('/token', json_answer({'error': 5}, 400)), 'token'),
    Refusal('callback-error-echoes-code', _code_in_error, 'authorization'),
]


@pytest.mark.parametrize('refusal', REFUSALS, ids=[r.id for r in REFUSALS])
def test_a_refused_callback(
    stubbed: Context, stub: StubProvider, tmp_path: Path, caplog: pytest.LogCaptureFixture, refusal: Refusal
):
    caplog.set_level(logging.DEBUG)
    client = _browser(stubbed)
    query = _query(stub.authorize(_login(client)))
    cookie = client.cookies['calcify_sign_in']
    refusal.sabotage(stub, client, query)

    response = client.get(f'/auth/oidc/callback?{urlencode(query)}')

    assert _redirect(response) == FAILED
    assert _set_cookie(response, 'calcify_session') is None
    assert _rows(tmp_path) == (0, 0)
    # Only an answer to this browser's sign-in uses its cookie up.
    assert (_set_cookie(response, 'calcify_sign_in') is None) == (refusal.step in {'state', 'cookie'})

    records = [logging.Formatter().format(r) for r in caplog.records if r.name.split('.')[0] == 'calcify']
    assert any(f'at the {refusal.step} step' in record for record in records)
    answer = f'{response.text}\n{response.headers}'
    # The state, the nonce and the code verifier; the return path after them is not a secret.
    for secret in (CLIENT_SECRET, CODE, 'made-up-code', cookie, *cookie.split('.')[:3], ACCESS_TOKEN, *stub.issued):
        assert secret not in answer
        assert not any(secret in record for record in records)


def test_an_error_code_is_logged(stubbed: Context, stub: StubProvider, caplog: pytest.LogCaptureFixture):
    client = _browser(stubbed)
    query = _query(stub.authorize(_login(client)))
    _access_denied(stub, client, query)

    _ = client.get(f'/auth/oidc/callback?{urlencode(query)}')

    assert "(exception=None, error='access_denied')" in caplog.text


def test_a_database_fault_is_logged_and_uses_the_sign_in_up(
    stubbed: Context, stub: StubProvider, caplog: pytest.LogCaptureFixture
):
    client = _browser(stubbed)
    callback = stub.authorize(_login(client))
    stubbed.database.close()

    response = client.get(callback)

    assert _redirect(response) == FAILED
    assert _set_cookie(response, 'calcify_session') is None
    cleared = _set_cookie(response, 'calcify_sign_in')
    assert cleared is not None
    assert cleared.startswith('calcify_sign_in="";')
    assert 'max-age=0' in _attributes(cleared)
    assert 'at the database step' in caplog.text


def _html(stub: StubProvider) -> Answer:
    return HTML


def _without_authorization_endpoint(stub: StubProvider) -> Answer:
    discovery = stub.discovery()
    del discovery['authorization_endpoint']
    return json_answer(discovery)


@pytest.mark.parametrize(
    'discovery',
    [None, _html, _without_authorization_endpoint],
    ids=['not-listening', 'html', 'no-authorization-endpoint'],
)
def test_login_fails_until_the_provider_answers_properly(
    attached: Context, caplog: pytest.LogCaptureFixture, discovery: Callable[[StubProvider], Answer] | None
):
    port = free_port()
    client = _browser(_use_provider(attached, f'http://127.0.0.1:{port}'))
    stub = None if discovery is None else StubProvider(port)
    try:
        if stub is not None and discovery is not None:
            stub.answers[DISCOVERY] = discovery(stub)

        response = client.get('/auth/login')

        assert _redirect(response) == FAILED
        assert 'set-cookie' not in response.headers
        assert 'at the discovery step' in caplog.text

        stub = stub or StubProvider(port)
        stub.answers.clear()
        assert _redirect(client.get(stub.authorize(_login(client)))) == SIGNED_IN
    finally:
        if stub is not None:
            stub.stop()
