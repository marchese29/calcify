"""What calcify asks of the identity provider, with Authlib doing the protocol (design doc 6.9)."""

import re
from collections.abc import Mapping

from authlib.integrations.starlette_client import OAuth, OAuthError, StarletteOAuth2App

from calcify.api.sign_in_cookie import PendingSignIn, ReturnPath
from calcify.db import Identity
from calcify.model.config import OidcConfig

_ERROR_CODE = re.compile('[a-z_]{1,64}')


class SignInError(Exception):
    """A failed sign-in: the step, and what is safe to log about why. None of the provider's own text."""

    def __init__(self, step: str, cause: Exception | None = None, *, error_code: str | None = None):
        super().__init__(step)
        self.step = step
        self.cause_type = type(cause).__name__ if cause else None
        if error_code is None and isinstance(cause, OAuthError):
            error_code = cause.error
        # The provider chooses the value, so it can be prose, the authorization code or not even a string.
        if error_code is not None and not _ERROR_CODE.fullmatch(str(error_code)):
            error_code = 'unrecognised'
        self.error_code = error_code


def _client(oidc: OidcConfig) -> StarletteOAuth2App:
    """A new one for every request: a client keeps what it fetched, even a document it can't use."""
    client: StarletteOAuth2App = OAuth().register(
        'calcify',
        client_id=oidc.client_id,
        client_secret=oidc.client_secret,
        server_metadata_url=f'{oidc.issuer.rstrip("/")}/.well-known/openid-configuration',
        client_kwargs={'scope': 'openid profile', 'code_challenge_method': 'S256'},
    )
    return client


async def authorization_request(
    oidc: OidcConfig, redirect_uri: str, return_to: ReturnPath
) -> tuple[str, PendingSignIn]:
    """The URL to send the browser to, and what to keep for the callback."""
    try:
        request = await _client(oidc).create_authorization_url(redirect_uri)
        return request['url'], PendingSignIn(request['state'], request['nonce'], request['code_verifier'], return_to)
    except Exception as error:
        raise SignInError('discovery', error) from None


async def fetch_identity(oidc: OidcConfig, redirect_uri: str, code: str, pending: PendingSignIn) -> Identity:
    """Redeem ``code`` and read who signed in.

    The whole exchange is here because Authlib raises unrelated exception types for an answer it can't use.
    """
    client = _client(oidc)
    step = 'discovery'
    try:
        metadata = await client.load_server_metadata()
        step = 'token'
        token = await client.fetch_access_token(
            redirect_uri=redirect_uri, code=code, code_verifier=pending.code_verifier
        )
        step = 'id token'
        claims = await client.parse_id_token(token, nonce=pending.nonce)
        if claims is None:
            raise SignInError(step)
        userinfo: Mapping[str, object] = {}
        if 'userinfo_endpoint' in metadata:
            step = 'userinfo'
            # Authlib compares the two ``sub`` claims only when the ID token's are here.
            token['userinfo'] = claims
            userinfo = await client.userinfo(token=token)
        step = 'claims'
        identity = Identity(
            claims['sub'],
            name=_text_claim('name', userinfo, claims),
            preferred_username=_text_claim('preferred_username', userinfo, claims),
        )
        _check_usable(claims['sub'], identity)
        return identity
    except SignInError:
        raise
    except Exception as error:
        raise SignInError(step, error) from None


def _check_usable(sub: object, identity: Identity):
    """Raise unless ``sub`` can be a member's permanent key and the database can store all of ``identity``."""
    if not isinstance(sub, str) or not sub.strip():
        raise SignInError('claims')
    for value in (identity.sub, identity.name, identity.preferred_username):
        if value is not None:
            _ = value.encode()  # An unpaired surrogate from a JSON escape raises.


def _text_claim(claim: str, userinfo: Mapping[str, object], id_token: Mapping[str, object]) -> str | None:
    """Userinfo's value, or else the ID token's, passing over one that is blank or not a string."""
    for claims in (userinfo, id_token):
        value = claims.get(claim)
        if isinstance(value, str) and value.strip():
            return value
    return None
