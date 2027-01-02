"""A test OpenID Connect provider, with two users unless told otherwise, run as a subprocess of the test run."""

import json
import subprocess
from collections.abc import Generator, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path

import httpx2
import pytest

from tests.support.process import answers, free_port, running_process

PROVIDER_SCRIPT = Path(__file__).with_name('oidc_provider.py')


class IdentityProviderError(Exception):
    """The provider could not be started, or failed while answering. A broken harness, never a failed assertion."""


@dataclass(frozen=True)
class Person:
    """A user the provider knows. The fields are the claims it gives about them."""

    sub: str
    name: str
    preferred_username: str


DANA = Person('sub-7f3a9c', 'Dana Tester', 'dana')
SAM = Person('sub-2b8e1d', 'Sam Tester', 'sam')


@dataclass(frozen=True)
class IdentityProvider:
    issuer: str
    client_id: str = 'calcify'
    client_secret: str = field(default='test-client-secret', repr=False)  # the provider accepts any client

    def authorize(self, authorization_url: str, person: Person = DANA) -> httpx2.Response:
        """Choose `person` at the provider's sign-in form. A sound request is answered with a redirect to the app."""
        response = httpx2.post(authorization_url, data={'sub': person.sub}, trust_env=False)
        if response.status_code >= 500:
            raise IdentityProviderError(f'the identity provider answered {response.status_code}: {response.text}')
        return response


def _uv(*arguments: str) -> str:
    """Run uv and give what it prints on stdout."""
    result = subprocess.run(['uv', *arguments], capture_output=True, text=True)
    if result.returncode != 0:
        raise IdentityProviderError(f"the identity provider's environment could not be prepared:\n{result.stderr}")
    return result.stdout.strip()


@contextmanager
def identity_provider_process(
    port: int,
    log: Path,
    script: Path = PROVIDER_SCRIPT,
    people: Sequence[Person] = (DANA, SAM),
    host: str = '127.0.0.1',
) -> Generator[IdentityProvider]:
    """Run the provider on `host` and `port`, knowing `people`, until the block ends.

    `host` is the address the provider listens on and the one its issuer names, so a browser on another
    device reaches it only when `host` is an address of this machine that the device can reach.
    """
    provider = IdentityProvider(f'http://{host}:{port}')
    users = [argument for person in people for argument in ('--user-claims', json.dumps(asdict(person)))]
    # Done before the startup timeout begins, as the first run may have to download the packages.
    _ = _uv('sync', '--locked', '--script', str(script))
    # Not `uv run`: stopping the process must stop the provider itself, even if it takes a kill.
    python = _uv('python', 'find', '--script', str(script))
    command = [python, str(script), '--host', host, '--port', str(port), *users]
    with running_process(command, log) as process:
        discovery = f'{provider.issuer}/.well-known/openid-configuration'
        if not answers(discovery, lambda: process.poll() is None):
            output = log.read_text(errors='replace')
            raise IdentityProviderError(f'the identity provider did not answer at {discovery}. Its output:\n{output}')
        yield provider


@pytest.fixture(scope='session')
def identity_provider(tmp_path_factory: pytest.TempPathFactory) -> Iterator[IdentityProvider]:
    with identity_provider_process(free_port(), tmp_path_factory.mktemp('identity') / 'provider.log') as provider:
        yield provider
