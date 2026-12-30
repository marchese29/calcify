"""The session cookie, and the check that reads it (design doc 7.4)."""

from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import APIKeyCookie

from calcify.api.context import attached_context
from calcify.db import SESSION_LIFETIME
from calcify.model.tasks import Member

SESSION_COOKIE = 'calcify_session'

# Raises 401 by itself when there is no cookie.
type SessionToken = Annotated[str, Depends(APIKeyCookie(name=SESSION_COOKIE))]


def require_member(request: Request, token: SessionToken) -> Member:
    """The signed-in member, or 401. Not ``async``, so the database is read off the event loop."""
    # Looked up here, not as a dependency, so a request with no cookie never needs it.
    member = attached_context(request).database.member_for_token(token)
    if member is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, 'Not authenticated')
    return member


type SignedInMember = Annotated[Member, Depends(require_member)]


def is_https(public_url: str) -> bool:
    """Whether cookies are ``Secure``."""
    return urlsplit(public_url).scheme == 'https'


def set_session_cookie(response: Response, token: str, public_url: str):
    _write_cookie(response, token, int(SESSION_LIFETIME.total_seconds()), public_url)


def clear_session_cookie(response: Response, public_url: str):
    _write_cookie(response, '', 0, public_url)


def _write_cookie(response: Response, value: str, max_age: int, public_url: str):
    """Setting and clearing share this: a browser clears a cookie only when the attributes match."""
    response.set_cookie(
        SESSION_COOKIE,
        value,
        max_age=max_age,
        path='/',
        secure=is_https(public_url),
        httponly=True,
        samesite='strict',
    )
