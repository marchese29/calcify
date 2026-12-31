"""The test server's JMAP event stream, read as a client of it would. Only Stalwart has one.

A request the server refuses raises `CalDavServerError`, as for CalDAV.
"""

from collections.abc import Generator, Iterator
from contextlib import contextmanager
from urllib.parse import urljoin, urlsplit

import httpx2
from pydantic import BaseModel, Field

from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import checked

ANNOUNCED_WITHIN_SECONDS = 10
_CALENDARS = 'urn:ietf:params:jmap:calendars'


class _Session(BaseModel):
    event_source_url: str = Field(alias='eventSourceUrl')
    primary_accounts: dict[str, str] = Field(alias='primaryAccounts')


class _StateChange(BaseModel):
    changed: dict[str, dict[str, str]]
    """The new state of each type that changed, by account id."""


def jmap_url(account: CalDavAccount) -> str:
    """Where the server of `account` gives its JMAP session resource."""
    return urljoin(account.url, '/.well-known/jmap')


def _changed_types(response: httpx2.Response, account_id: str) -> Iterator[set[str]]:
    for line in response.iter_lines():
        if line.startswith('data:'):
            change = _StateChange.model_validate_json(line.removeprefix('data:'))
            if account_id in change.changed:
                yield set(change.changed[account_id])


@contextmanager
def state_changes(account: CalDavAccount, *types: str) -> Generator[Iterator[set[str]]]:
    """Hold open the account's event stream for `types` until the block ends.

    Each item is the types that one announcement names for the account. A wait for one raises `httpx2.ReadTimeout` after
    `ANNOUNCED_WITHIN_SECONDS`.
    """
    auth = (account.username, account.password)
    with httpx2.Client(auth=auth, trust_env=False, timeout=ANNOUNCED_WITHIN_SECONDS) as client:
        answer = checked(client.get(jmap_url(account), follow_redirects=True))
        session = _Session.model_validate_json(answer.content)
        # The host Stalwart names is its configured one, which is not where the test reaches it.
        template = urlsplit(session.event_source_url)
        path = f'{template.path}?{template.query}'.format(types=','.join(types), closeafter='no', ping=0)
        with client.stream('GET', urljoin(account.url, path)) as stream:
            yield _changed_types(checked(stream), session.primary_accounts[_CALENDARS])
