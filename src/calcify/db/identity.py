"""Who signed in, and the member id and name made from it at their first sign-in."""

import re
import unicodedata
from dataclasses import dataclass

from calcify.model.tasks import MemberId

_MAX_BASE_ID_LENGTH = 40


@dataclass(frozen=True, slots=True)
class Identity:
    """What the identity provider says about someone. A blank ``name`` or ``preferred_username`` becomes ``None``."""

    sub: str
    name: str | None = None
    preferred_username: str | None = None

    def __post_init__(self):
        object.__setattr__(self, 'name', _claim(self.name))
        object.__setattr__(self, 'preferred_username', _claim(self.preferred_username))


def _claim(value: str | None) -> str | None:
    return value if value and value.strip() else None


def base_member_id(identity: Identity) -> MemberId:
    """The member's id, unless it is already taken."""
    username = (identity.preferred_username or '').partition('@')[0]
    return _id_from(username) or _id_from(identity.name or '') or 'member'


def _id_from(source: str) -> str:
    """Empty when nothing of ``source`` survives."""
    unaccented = ''.join(c for c in unicodedata.normalize('NFKD', source) if not unicodedata.combining(c))
    slug = re.sub('[^a-z0-9]+', '-', unaccented.lower()).strip('-')
    return slug[:_MAX_BASE_ID_LENGTH].rstrip('-')


def member_name(identity: Identity, member_id: MemberId) -> str:
    return identity.name or identity.preferred_username or member_id
