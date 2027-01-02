"""The cookie that carries a sign-in from ``/auth/login`` to the callback (design doc 7.4)."""

import re
from dataclasses import dataclass
from datetime import timedelta
from typing import NewType, Self
from urllib.parse import quote, unquote

from fastapi import Response

from calcify.api.session import is_https

SIGN_IN_COOKIE = 'calcify_sign_in'
_LIFETIME = timedelta(minutes=10)
# A browser reads ``//`` and ``/\`` as the start of a host, and drops tabs and newlines before it looks.
_PLAIN_PATH = re.compile(r'/(?!/)(?:(?![\\?#])[!-~])*')
# Keeps the cookie under the 4096 bytes a browser stores.
_LONGEST_PATH = 1000


ReturnPath = NewType('ReturnPath', str)
"""A path on this origin that ``return_path()`` has checked."""


def return_path(asked: str) -> ReturnPath:
    """``asked`` if it is a plain path on this origin, else ``/``."""
    return ReturnPath(asked if len(asked) <= _LONGEST_PATH and _PLAIN_PATH.fullmatch(asked) else '/')


@dataclass(frozen=True, slots=True)
class PendingSignIn:
    """What the callback needs from login."""

    state: str
    nonce: str
    code_verifier: str
    return_to: ReturnPath
    """Where a successful sign-in ends."""

    @classmethod
    def parse(cls, cookie: str | None) -> Self | None:
        """``None`` for a missing or unreadable cookie."""
        parts = (cookie or '').split('.', 3)
        if len(parts) != 4 or not all(parts):
            return None
        state, nonce, code_verifier, return_to = parts
        return cls(state, nonce, code_verifier, return_path(unquote(return_to)))


def set_sign_in_cookie(response: Response, pending: PendingSignIn, public_url: str):
    # Authlib makes the first three from letters and digits, so a dot can separate them. The path goes last,
    # as it may hold dots, and percent-encoded so the cookie needs no quoting.
    value = f'{pending.state}.{pending.nonce}.{pending.code_verifier}.{quote(pending.return_to, safe="")}'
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
