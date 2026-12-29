"""The HTTP API (design doc section 7). Every handler is a typed stub for now."""

from fastapi import APIRouter

from calcify.api import auth, events, tasks, templates

router = APIRouter()
router.include_router(events.router)
router.include_router(tasks.router)
router.include_router(templates.router)
router.include_router(auth.router)
