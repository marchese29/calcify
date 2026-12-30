"""An OpenID Connect provider whose answers a test chooses, for what the real test provider can't produce."""

import base64
import hashlib
import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import override
from urllib.parse import parse_qs, urlencode, urlsplit

from joserfc import jwt
from joserfc.jwk import RSAKey

DISCOVERY = '/.well-known/openid-configuration'
CODE = 'stub-code'
"""The only code the token endpoint redeems."""

_KEY = RSAKey.generate_key(2048, parameters={'kid': 'stub'})


@dataclass(frozen=True)
class Answer:
    body: str
    status: int = 200
    content_type: str = 'application/json'


def json_answer(value: object, status: int = 200) -> Answer:
    return Answer(json.dumps(value), status)


HTML = Answer('<html>Something else entirely</html>', content_type='text/html')


class _Handler(BaseHTTPRequestHandler):
    def __init__(self, respond: Callable[[str, dict[str, str]], Answer], *args: object):
        self._respond = respond
        super().__init__(*args)  # pyright: ignore[reportArgumentType]  # what the server passes on

    def do_GET(self):
        self._send(self._respond(self.path, {}))

    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length'])).decode()
        self._send(self._respond(self.path, {name: values[0] for name, values in parse_qs(body).items()}))

    def _send(self, answer: Answer):
        body = answer.body.encode()
        self.send_response(answer.status)
        self.send_header('Content-Type', answer.content_type)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        _ = self.wfile.write(body)

    @override
    def log_message(self, format: str, *args: object):
        pass


class StubProvider:
    """Serves from construction until ``stop``. As it comes, it signs in ``sub-1``, named Dan."""

    def __init__(self, port: int = 0):
        self.answers: dict[str, Answer] = {}
        """By path. Each replaces what the stub would have said."""
        self.id_token_claims: Mapping[str, object] = {'sub': 'sub-1', 'name': 'Dan'}
        self.userinfo: Mapping[str, object] = {'sub': 'sub-1'}
        self.nonce = ''
        """Goes into the ID token. ``authorize`` takes it from the authorization request."""
        self.issued: list[str] = []
        """Every access and ID token handed out."""
        self._challenge = ''
        self._server = ThreadingHTTPServer(('127.0.0.1', port), partial(_Handler, self._respond))
        self.issuer = f'http://127.0.0.1:{self._server.server_port}'
        self._thread = Thread(target=self._server.serve_forever, args=(0.01,))
        self._thread.start()

    def stop(self):
        """Nothing is listening afterwards. Safe to call again."""
        self._server.shutdown()
        self._server.server_close()
        self._thread.join()

    def discovery(self) -> dict[str, object]:
        return {
            'issuer': self.issuer,
            'authorization_endpoint': f'{self.issuer}/authorize',
            'token_endpoint': f'{self.issuer}/token',
            'userinfo_endpoint': f'{self.issuer}/userinfo',
            'jwks_uri': f'{self.issuer}/jwks',
        }

    def authorize(self, authorization_url: str) -> str:
        """Where the provider would send the browser back to."""
        query = {name: values[0] for name, values in parse_qs(urlsplit(authorization_url).query).items()}
        self.nonce, self._challenge = query['nonce'], query['code_challenge']
        return f'{query["redirect_uri"]}?{urlencode({"code": CODE, "state": query["state"]})}'

    def _respond(self, path: str, form: dict[str, str]) -> Answer:
        if path in self.answers:
            return self.answers[path]
        match path:
            case '/token':
                return self._token(form)
            case '/jwks':
                return json_answer({'keys': [_KEY.as_dict(private=False)]})
            case '/userinfo':
                return json_answer(self.userinfo)
            case _ if path == DISCOVERY:
                return json_answer(self.discovery())
            case _:
                return Answer('', 404)

    def _token(self, form: dict[str, str]) -> Answer:
        digest = hashlib.sha256(form['code_verifier'].encode()).digest()
        if form['code'] != CODE or base64.urlsafe_b64encode(digest).decode().rstrip('=') != self._challenge:
            # Repeating the request, as some providers do.
            return json_answer({'error': 'invalid_grant', 'error_description': f'bad code {form["code"]}'}, 400)
        now = int(time.time())
        claims = {'iss': self.issuer, 'aud': 'calcify', 'iat': now, 'exp': now + 300, 'nonce': self.nonce}
        id_token = jwt.encode({'alg': 'RS256', 'kid': 'stub'}, claims | dict(self.id_token_claims), _KEY)
        access_token = f'stub-access-token-{len(self.issued)}'
        self.issued += [access_token, id_token]
        return json_answer({'access_token': access_token, 'token_type': 'Bearer', 'id_token': id_token})
