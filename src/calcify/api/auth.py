"""Sign-in and the signed-in member (design doc 6.9, 7.3 and 7.4)."""

import logging
from typing import Annotated

from fastapi import APIRouter, Cookie, HTTPException, Response, status
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse

from calcify.api.context import AttachedContext, Context
from calcify.api.provider import SignInError, authorization_request, fetch_identity
from calcify.api.schemas import Member
from calcify.api.session import SessionToken, SignedInMember, clear_session_cookie, set_session_cookie
from calcify.api.sign_in_cookie import SIGN_IN_COOKIE, PendingSignIn, clear_sign_in_cookie, set_sign_in_cookie
from calcify.api.wire import wire_member
from calcify.db import Identity

api_router = APIRouter(tags=['auth'])
"""The routes under ``/api``, which need a session."""
logout_router = APIRouter(tags=['auth'])
"""Logout needs a session, but stays under ``/auth`` and not ``/api``."""
sign_in_router = APIRouter(tags=['auth'])
"""The routes that start and finish a sign-in, so they can't require a session."""

_log = logging.getLogger(__name__)


def _redirect_uri(public_url: str) -> str:
    """Built from the config, never from the request's ``Host`` header."""
    return f'{public_url.rstrip("/")}/auth/oidc/callback'


def _log_failure(failure: SignInError):
    _log.warning(
        'Sign-in failed at the %s step (exception=%s, error=%r)', failure.step, failure.cause_type, failure.error_code
    )


def _refused(failure: SignInError) -> JSONResponse:
    _log_failure(failure)
    return JSONResponse({'detail': 'Sign-in failed'}, status.HTTP_400_BAD_REQUEST)


async def _start_session(context: Context, identity: Identity) -> Response:
    """The redirect into the app, or a 500 for a database fault, which is returned so it can carry cookies."""
    try:
        token = (await context.membership.sign_in(identity)).token
    except Exception:
        _log.exception('Sign-in failed at the database step')
        return PlainTextResponse('Internal Server Error', status.HTTP_500_INTERNAL_SERVER_ERROR)
    response = RedirectResponse('/', status.HTTP_302_FOUND)
    set_session_cookie(response, token, context.public_url)
    return response


@sign_in_router.get('/auth/login', response_class=RedirectResponse, status_code=status.HTTP_302_FOUND)
async def login(context: AttachedContext) -> RedirectResponse:
    """Start an OpenID Connect sign-in: redirect to the identity provider."""
    try:
        url, pending = await authorization_request(context.oidc, _redirect_uri(context.public_url))
    except SignInError as failure:
        _log_failure(failure)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, 'The identity provider could not be used') from None
    response = RedirectResponse(url, status.HTTP_302_FOUND)
    set_sign_in_cookie(response, pending, context.public_url)
    return response


@logout_router.post('/auth/logout', status_code=status.HTTP_204_NO_CONTENT)
def logout(token: SessionToken, context: AttachedContext, response: Response) -> None:
    """End the session and clear its cookie."""
    context.database.end_session(token)
    clear_session_cookie(response, context.public_url)


@sign_in_router.get('/auth/oidc/callback', response_class=RedirectResponse, status_code=status.HTTP_302_FOUND)
async def oidc_callback(
    context: AttachedContext,
    sign_in_cookie: Annotated[str | None, Cookie(alias=SIGN_IN_COOKIE)] = None,
    state: str | None = None,
    code: str | None = None,
    error: str | None = None,
) -> Response:
    """Finish an OpenID Connect sign-in: set the session cookie and redirect into the app."""
    # A request that isn't the answer to this browser's sign-in leaves the cookie, so it can't break one in progress.
    pending = PendingSignIn.parse(sign_in_cookie)
    if pending is None:
        return _refused(SignInError('cookie'))
    if state != pending.state:
        return _refused(SignInError('state'))

    try:
        if error is not None:
            raise SignInError('authorization', error_code=error)
        if code is None:
            raise SignInError('code')
        identity = await fetch_identity(context.oidc, _redirect_uri(context.public_url), code, pending)
    except SignInError as failure:
        response = _refused(failure)
    else:
        response = await _start_session(context, identity)
    clear_sign_in_cookie(response, context.public_url)
    return response


@api_router.get('/me')
async def me(member: SignedInMember) -> Member:
    """The signed-in member."""
    return wire_member(member)
