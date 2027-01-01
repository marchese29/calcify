"""The HTTP API (design doc section 7)."""

from fastapi import APIRouter, Depends

from calcify.api import auth, events, members, schedules, status, tasks, templates
from calcify.api.context import Context, attach
from calcify.api.membership import Membership
from calcify.api.session import require_member
from calcify.api.template_catalog import TemplateCatalog

__all__ = ['Context', 'Membership', 'TemplateCatalog', 'attach', 'router']

# Every route on a router included here needs a session.
_signed_in = APIRouter(dependencies=[Depends(require_member)])
_signed_in.include_router(auth.logout_router)

_api = APIRouter(prefix='/api')
_api.include_router(events.router)
_api.include_router(tasks.router)
_api.include_router(tasks.finished_router)
_api.include_router(templates.router)
_api.include_router(schedules.router)
_api.include_router(members.router)
_api.include_router(status.router)
_api.include_router(auth.api_router)
_signed_in.include_router(_api)

router = APIRouter()
router.include_router(_signed_in)
router.include_router(auth.sign_in_router)
