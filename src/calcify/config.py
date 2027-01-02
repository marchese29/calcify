"""Loading the TOML config file."""

import tomllib
from datetime import date
from ipaddress import ip_address, ip_network
from pathlib import Path
from typing import Annotated, Self
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, available_timezones

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, model_validator

from calcify.model.config import CalDavConfig, Config, OidcConfig


class ConfigError(Exception):
    """The config file can't be used. Never holds or chains anything that could quote a secret."""


def _http_url(url: str) -> str:
    try:
        parts = urlsplit(url)
        valid = (
            parts.scheme in ('http', 'https')
            and bool(parts.hostname)
            and parts.port != 0  # reading it raises for one that isn't a number or is over 65535
            and not any(char.isspace() for char in url)
        )
    except ValueError:  # its message can quote a password written into the URL
        valid = False
    if not valid:
        raise ValueError('not an http or https URL with a host, a usable port and no spaces')
    return url


def _without_query_or_fragment(url: str) -> str:
    # Looks for the marks themselves: a bare `?` or `#` parses as empty, and still swallows an appended path.
    if '?' in url or '#' in url:
        raise ValueError('has a query or fragment')
    return url


def _known_zone(name: str) -> str:
    if name not in available_timezones():
        raise ValueError('unknown timezone')
    return name


type _HttpUrl = Annotated[str, AfterValidator(_http_url)]
type _NonEmpty = Annotated[str, Field(min_length=1)]


class _Table(BaseModel):
    """A table in the file. Types are exact and unknown keys are refused."""

    model_config = ConfigDict(strict=True, extra='forbid')


class _CalDavTable(_Table):
    url: _HttpUrl
    username: _NonEmpty
    password: _NonEmpty
    exclude_lists: list[str] = []
    # The default is not validated, so only an empty list written in the file is refused.
    only_lists: Annotated[list[str], Field(min_length=1)] = []
    poll_interval_seconds: int | None = Field(default=None, ge=1)
    jmap_url: _HttpUrl | None = None

    @model_validator(mode='after')
    def _one_way_to_choose_lists(self) -> Self:
        # By what the file holds, so that an empty exclude_lists counts too.
        if {'exclude_lists', 'only_lists'} <= self.model_fields_set:
            raise ValueError('has both only_lists and exclude_lists; remove one')
        return self

    def to_config(self) -> CalDavConfig:
        return CalDavConfig(
            url=self.url,
            username=self.username,
            password=self.password,
            exclude_lists=tuple(self.exclude_lists),
            # With push, polling only catches what was never announced, so it is slow.
            poll_interval_seconds=self.poll_interval_seconds or (45 if self.jmap_url is None else 300),
            jmap_url=self.jmap_url,
            only_lists=tuple(self.only_lists),
        )


class _OidcTable(_Table):
    issuer: _HttpUrl
    client_id: _NonEmpty
    client_secret: _NonEmpty


class _TestingTable(_Table):
    """Settings for tests only."""

    today: date


# Spelled out, as `is_private` also counts link-local, unspecified and reserved addresses.
_PRIVATE_NETWORKS = tuple(ip_network(each) for each in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', 'fc00::/7'))


def _on_this_machine_or_its_network(url: str) -> bool:
    """Whether `url` names this machine, or an address on a private network."""
    host = urlsplit(url).hostname or ''
    if host == 'localhost':
        return True
    try:
        address = ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or any(address in network for network in _PRIVATE_NETWORKS)


class _ConfigFile(_Table):
    database: _NonEmpty
    public_url: Annotated[
        _HttpUrl, AfterValidator(_without_query_or_fragment), AfterValidator(lambda url: url.rstrip('/'))
    ]
    timezone: Annotated[str, AfterValidator(_known_zone)]
    caldav: _CalDavTable
    oidc: _OidcTable
    admin: Annotated[str, Field(pattern=r'^[a-z0-9-]+$')] | None = None
    testing: _TestingTable | None = None

    @model_validator(mode='after')
    def _testing_only_on_this_machine_or_its_network(self) -> Self:
        if self.testing is not None and not _on_this_machine_or_its_network(self.public_url):
            raise ValueError(
                '[testing] is refused unless public_url is on this machine or its own network, '
                'such as http://localhost or http://192.168.1.20'
            )
        return self

    def to_config(self) -> Config:
        return Config(
            database=Path(self.database),
            public_url=self.public_url,
            timezone=ZoneInfo(self.timezone),
            caldav=self.caldav.to_config(),
            oidc=OidcConfig(
                issuer=self.oidc.issuer,
                client_id=self.oidc.client_id,
                client_secret=self.oidc.client_secret,
            ),
            admin=self.admin,
            pinned_today=None if self.testing is None else self.testing.today,
        )


def load_config(path: Path) -> Config:
    """Raises ``ConfigError`` for every problem with the file."""
    try:
        file = _ConfigFile.model_validate(tomllib.loads(path.read_bytes().decode()))
    except OSError as error:
        problem = f'cannot be read: {error.strerror}'
    except UnicodeDecodeError:
        problem = 'is not UTF-8'
    except tomllib.TOMLDecodeError as error:
        problem = f'is not TOML: {error}'
    except ValidationError as error:
        problem = '; '.join(f'{".".join(map(str, each["loc"]))}: {each["msg"]}' for each in error.errors())
    else:
        return file.to_config()
    # Raised out here so that nothing is chained: the errors above hold the file's contents, secrets included.
    raise ConfigError(f'{path}: {problem}')
