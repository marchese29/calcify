"""The settings in the config file. Secrets are kept out of every ``repr``."""

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

from calcify.model.tasks import ListId, MemberId


@dataclass(frozen=True, slots=True)
class CalDavConfig:
    url: str
    username: str
    password: str = field(repr=False)
    exclude_lists: tuple[ListId, ...] = ()
    poll_interval_seconds: int = 45
    """At least 1, so tests can poll quickly. 30 to 60 is the normal range without push, and 300 with it."""
    jmap_url: str | None = None
    """The URL of the server's JMAP session resource. ``None`` means no push."""
    only_lists: tuple[ListId, ...] = ()
    """The only lists to manage. Empty means all but ``exclude_lists``."""


@dataclass(frozen=True, slots=True)
class OidcConfig:
    issuer: str
    client_id: str
    client_secret: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class Config:
    database: Path
    public_url: str
    """The address calcify is reached on. The redirect URI is this plus ``/auth/oidc/callback``."""
    timezone: ZoneInfo
    """For times other clients write without a zone."""
    caldav: CalDavConfig
    oidc: OidcConfig
    admin: MemberId | None = None
    """The member who may manage members. ``None`` means nobody."""
    pinned_today: date | None = None
    """For tests: the day the server takes it to be. ``None`` means the real one."""
