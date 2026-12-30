"""The test identity provider, signed in to without calcify."""

import base64
import json
import shutil
import socket
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from typing import override
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx2
import pytest

from tests.support.identity_provider import (
    DANA,
    PROVIDER_SCRIPT,
    SAM,
    IdentityProvider,
    IdentityProviderError,
    Person,
    identity_provider_process,
)
from tests.support.process import free_port

REDIRECT_URI = 'http://127.0.0.1:1/auth/oidc/callback'  # never requested


@pytest.mark.parametrize('person', [DANA, SAM], ids=lambda person: person.preferred_username)
def test_authorization_code_sign_in_gives_the_users_claims(identity_provider: IdentityProvider, person: Person):
    with httpx2.Client(trust_env=False) as client:
        discovery = client.get(f'{identity_provider.issuer}/.well-known/openid-configuration').json()
        query = urlencode(
            {
                'response_type': 'code',
                'client_id': identity_provider.client_id,
                'redirect_uri': REDIRECT_URI,
                'scope': 'openid profile',
                'state': 'some-state',
                'nonce': 'some-nonce',
            }
        )

        redirect = identity_provider.authorize(f'{discovery["authorization_endpoint"]}?{query}', person)

        assert redirect.status_code == 302, redirect.text
        location = redirect.headers['Location']
        assert location.startswith(f'{REDIRECT_URI}?')
        returned = parse_qs(urlsplit(location).query)
        assert returned['state'] == ['some-state']
        tokens = client.post(
            discovery['token_endpoint'],
            data={'grant_type': 'authorization_code', 'code': returned['code'][0], 'redirect_uri': REDIRECT_URI},
            auth=(identity_provider.client_id, identity_provider.client_secret),
        ).json()
        userinfo = client.get(
            discovery['userinfo_endpoint'], headers={'Authorization': f'Bearer {tokens["access_token"]}'}
        ).json()

    payload = tokens['id_token'].split('.')[1]
    id_token = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))
    for claims in (id_token, userinfo):
        assert (claims['sub'], claims['name'], claims['preferred_username']) == (
            person.sub,
            person.name,
            person.preferred_username,
        )
    assert (id_token['iss'], id_token['nonce']) == (identity_provider.issuer, 'some-nonce')


class _FailingProvider(BaseHTTPRequestHandler):
    def do_POST(self):
        _ = self.rfile.read(int(self.headers['Content-Length']))
        self.send_error(500)

    @override
    def log_message(self, format: str, *args: object):
        pass


def test_provider_that_fails_to_answer_is_a_broken_harness():
    with HTTPServer(('127.0.0.1', 0), _FailingProvider) as server:
        server.timeout = 10  # so the thread ends even if nothing connects
        thread = Thread(target=server.handle_request)
        thread.start()
        provider = IdentityProvider(f'http://127.0.0.1:{server.server_port}')
        with pytest.raises(IdentityProviderError, match='answered 500'):
            _ = provider.authorize(f'{provider.issuer}/oauth2/authorize')
        thread.join()


def test_environment_that_cannot_be_prepared_is_a_broken_harness(tmp_path: Path):
    script = Path(shutil.copy(PROVIDER_SCRIPT, tmp_path))
    lock = Path(shutil.copy(f'{PROVIDER_SCRIPT}.lock', tmp_path))
    _ = script.write_text(script.read_text().replace('authlib<1.10', 'authlib<1.9'))  # the lock is now stale
    locked = lock.read_bytes()

    with pytest.raises(IdentityProviderError, match='needs to be updated'):
        with identity_provider_process(free_port(), tmp_path / 'log', script):
            pass

    assert lock.read_bytes() == locked


def test_provider_is_gone_once_its_block_ends(tmp_path: Path):
    with identity_provider_process(free_port(), tmp_path / 'log') as provider:
        pass

    with pytest.raises(httpx2.ConnectError):
        _ = httpx2.get(provider.issuer, trust_env=False)


def test_provider_that_cannot_start_is_a_broken_harness(tmp_path: Path):
    with socket.socket() as taken:
        taken.bind(('127.0.0.1', 0))  # not listening, so nothing answers on the port
        with pytest.raises(IdentityProviderError, match='address already in use'):
            with identity_provider_process(taken.getsockname()[1], tmp_path / 'log'):
                pass
