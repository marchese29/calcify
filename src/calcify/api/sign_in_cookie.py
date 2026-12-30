"""The cookie that carries a sign-in from ``/auth/login`` to the callback (design doc 7.4)."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Self

from fastapi import Response

from calcify.api.session import is_https

SIGN_IN_COOKIE = 'calcify_sign_in'
_LIFETIME = timedelta(minutes=10)


@dataclass(frozen=True, slots=True)
class PendingSignIn:
    """What login sent to the identity provider and the callback needs again."""

    state: str
    nonce: str
    code_verifier: str

    @classmethod
    def parse(cls, cookie: str | None) -> Self | None:
        """``None`` for a missing or unreadable cookie."""
        parts = (cookie or '').split('.')
        return cls(*parts) if len(parts) == 3 and all(parts) else None


def set_sign_in_cookie(response: Response, pending: PendingSignIn, public_url: str):
    # Authlib makes all three from letters and digits, so a dot can separate them.
    value = f'{pending.state}.{pending.nonce}.{pending.code_verifier}'
    _write_cookie(response, value, int(_LIFETIME.total_seconds()), public_url)


def clear_sign_in_cookie(response: Response, public_url: str):
    _write_cookie(response, '', 0, public_url)


def _write_cookie(response: Response, value: str, max_age: int, public_url: str):
    # Lax, not Strict: the browser reaches the callback from the provider's site.
    response.set_cookie(
        SIGN_IN_COOKIE,
        value,
        max_age=max_age,
        path='/auth/oidc/callback',
        secure=is_https(public_url),
        httponly=True,
        samesite='lax',
    )
