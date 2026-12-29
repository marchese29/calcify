"""Sign-in and the signed-in member (design doc 6.9, 7.3 and 7.4)."""

from fastapi import APIRouter, Response, status
from fastapi.responses import RedirectResponse

from calcify.api.schemas import LoginRequest, Member

router = APIRouter(tags=['auth'])


@router.post('/auth/login')
async def login(body: LoginRequest, response: Response) -> Member:
    """Sign in with a username and password. Sets the session cookie."""
    raise NotImplementedError


@router.post('/auth/logout', status_code=status.HTTP_204_NO_CONTENT)
async def logout(response: Response) -> None:
    """End the session and clear its cookie."""
    raise NotImplementedError


@router.get('/auth/oidc/callback', response_class=RedirectResponse)
async def oidc_callback(code: str, state: str) -> RedirectResponse:
    """Finish an OpenID Connect sign-in: set the session cookie and redirect into the app."""
    raise NotImplementedError


@router.get('/me')
async def me() -> Member:
    """The signed-in member."""
    raise NotImplementedError
