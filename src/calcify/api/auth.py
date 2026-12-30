"""Sign-in and the signed-in member (design doc 6.9, 7.3 and 7.4)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from fastapi.responses import RedirectResponse

from calcify.api.context import Context, attached_context
from calcify.api.schemas import Member
from calcify.api.session import SessionToken, SignedInMember, clear_session_cookie

router = APIRouter(tags=['auth'])
sign_in_router = APIRouter(tags=['auth'])
"""The routes that start and finish a sign-in, so they can't require a session."""


@sign_in_router.get('/auth/login', response_class=RedirectResponse, status_code=status.HTTP_302_FOUND)
async def login() -> RedirectResponse:
    """Start an OpenID Connect sign-in: redirect to the identity provider."""
    raise NotImplementedError


@router.post('/auth/logout', status_code=status.HTTP_204_NO_CONTENT)
def logout(token: SessionToken, context: Annotated[Context, Depends(attached_context)], response: Response) -> None:
    """End the session and clear its cookie."""
    context.database.end_session(token)
    clear_session_cookie(response, context.public_url)


@sign_in_router.get('/auth/oidc/callback', response_class=RedirectResponse)
async def oidc_callback(code: str, state: str) -> RedirectResponse:
    """Finish an OpenID Connect sign-in: set the session cookie and redirect into the app."""
    raise NotImplementedError


@router.get('/me')
async def me(member: SignedInMember) -> Member:
    """The signed-in member."""
    return Member(id=member.id, name=member.name)
