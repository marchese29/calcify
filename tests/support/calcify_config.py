"""calcify's config file, for the suites that start a real server."""

import json
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from tests.support.caldav import CalDavAccount
from tests.support.identity_provider import IdentityProvider


def write_config(
    config: Path,
    *,
    database: Path,
    public_url: str,
    caldav: CalDavAccount,
    identity_provider: IdentityProvider,
    poll_interval_seconds: int,
    admin: str | None = None,
    exclude_lists: Sequence[str] = (),
    jmap_url: str | None = None,
    today: date | None = None,
):
    """Write calcify's config file to `config`. `today` pins the server's day."""
    admin_line = '' if admin is None else f'admin = {json.dumps(admin)}'
    jmap_line = '' if jmap_url is None else f'jmap_url = {json.dumps(jmap_url)}'
    testing_table = '' if today is None else f'[testing]\ntoday = {today.isoformat()}'
    # A JSON string or list of strings is written the same way in TOML.
    _ = config.write_text(f"""\
database = {json.dumps(str(database))}
public_url = {json.dumps(public_url)}
timezone = "America/Los_Angeles"
{admin_line}

[caldav]
url = {json.dumps(caldav.url)}
username = {json.dumps(caldav.username)}
password = {json.dumps(caldav.password)}
exclude_lists = {json.dumps(list(exclude_lists))}
poll_interval_seconds = {poll_interval_seconds}
{jmap_line}

[oidc]
issuer = {json.dumps(identity_provider.issuer)}
client_id = {json.dumps(identity_provider.client_id)}
client_secret = {json.dumps(identity_provider.client_secret)}
{testing_table}
""")
