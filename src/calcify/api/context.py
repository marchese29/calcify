"""What the routes need at run time, attached to the app by whoever starts it."""

from dataclasses import dataclass

from fastapi import FastAPI, Request

from calcify.db import Database
from calcify.model.config import OidcConfig


@dataclass(frozen=True, slots=True)
class Context:
    database: Database
    public_url: str
    """The address calcify is reached on, as in the config."""
    oidc: OidcConfig


def attach(app: FastAPI, context: Context):
    app.state.context = context


def attached_context(request: Request) -> Context:
    return request.app.state.context
