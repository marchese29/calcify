"""Stalwart, run in Docker, set up with its command line tool and given accounts over its management API."""

import json
import secrets
import subprocess
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from urllib.parse import urljoin

import httpx2
from pydantic import BaseModel, Field, ValidationError

from tests.support.caldav import CalDavAccount, CalDavServerError, wait_until_answering
from tests.support.process import free_port

SERVER_IMAGE = 'ghcr.io/stalwartlabs/stalwart:v1.2.2'
CLI_IMAGE = 'ghcr.io/stalwartlabs/cli:1.0.14'
DOMAIN = 'calcify.test'


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    """Run a Docker command, whatever its exit status."""
    try:
        return subprocess.run(['docker', *args], capture_output=True, text=True)
    except OSError as error:
        raise CalDavServerError(f'Stalwart needs Docker, which could not be run: {error}') from error


def _docker_failed(command: str, done: subprocess.CompletedProcess[str]) -> CalDavServerError:
    return CalDavServerError(f'Docker failed on `docker {command}`:\n{done.stderr}')


def _docker(*args: str) -> str:
    """Run a Docker command that must succeed and return what it printed."""
    done = _run(*args)
    if done.returncode != 0:
        raise _docker_failed(args[0], done)
    return done.stdout


def _logs(container: str) -> str:
    """What the server in `container` logged. Stalwart logs to stderr, so this reads both streams."""
    done = _run('logs', container)
    return done.stdout + done.stderr


def _running(container: str) -> bool:
    return _run('inspect', '--format={{.State.Running}}', container).stdout.strip() == 'true'


def _admin(container: str, password: str, *args: str) -> str:
    """Run the Stalwart command line tool as the administrator of the server in `container`."""
    done = _run(
        'run',
        '--rm',
        f'--network=container:{container}',
        '--env=STALWART_URL=http://127.0.0.1:8080',
        '--env=STALWART_USER=admin',
        f'--env=STALWART_PASSWORD={password}',
        CLI_IMAGE,
        *args,
    )
    if done.returncode == 125:  # Docker's own failure, such as an image it can't pull
        raise _docker_failed('run', done)
    if done.returncode != 0:
        raise CalDavServerError(f'Stalwart refused `{args[0]} {args[1]}`:\n{done.stderr}')
    return done.stdout


class _Created(BaseModel):
    new: object


class _SetResult(BaseModel):
    created: _Created


class _AccountCreated(BaseModel):
    """The management API's answer when it has made the account. A refusal, which is also a 200, doesn't parse."""

    method_responses: tuple[tuple[str, _SetResult, str]] = Field(alias='methodResponses')


@dataclass(frozen=True)
class StalwartServer:
    url: str
    container: str
    domain_id: str
    admin_password: str = field(repr=False)

    def add_account(self) -> CalDavAccount:
        name = f'user-{secrets.token_hex(4)}'
        password = secrets.token_hex(16)
        account = {
            '@type': 'User',
            'name': name,
            'domainId': self.domain_id,
            'credentials': {'0': {'@type': 'Password', 'secret': password}},
        }
        # The request the command line tool sends for `create Account/User`, without starting a container.
        request = {
            'using': ['urn:ietf:params:jmap:core', 'urn:stalwart:jmap'],
            'methodCalls': [['x:Account/set', {'create': {'new': account}}, '0']],
        }
        try:
            response = httpx2.post(
                urljoin(self.url, '/jmap'),
                auth=('admin', self.admin_password),
                json=request,
                timeout=30,
                trust_env=False,
            )
        except httpx2.TransportError as error:
            raise CalDavServerError(f'Stalwart could not be asked for an account: {error}') from error
        try:
            _ = _AccountCreated.model_validate_json(response.content)
        except ValidationError as error:
            raise CalDavServerError(
                f'Stalwart refused to create an account ({response.status_code}):\n{response.text}'
            ) from error
        return CalDavAccount(self.url, f'{name}@{DOMAIN}', password)


@contextmanager
def stalwart_server() -> Generator[StalwartServer]:
    """Run Stalwart on a free local port until the block ends, then remove it and its volumes."""
    port = free_port()
    origin = f'http://127.0.0.1:{port}'
    container = f'calcify-test-stalwart-{secrets.token_hex(4)}'
    password = secrets.token_hex(16)
    _ = _docker(
        'create',
        f'--name={container}',
        f'--publish=127.0.0.1:{port}:8080',
        f'--env=STALWART_RECOVERY_ADMIN=admin:{password}',
        SERVER_IMAGE,
    )

    def wait():
        wait_until_answering(origin, 'Stalwart', lambda: _logs(container), lambda: _running(container))

    def configure(*args: str):
        """Change settings, then restart the server so that they apply."""
        _ = _admin(container, password, 'update', *args)
        _ = _docker('restart', container)
        wait()

    try:
        _ = _docker('start', container)
        wait()
        configure(
            'Bootstrap',
            f'--field=defaultHostname={DOMAIN}',
            f'--field=defaultDomain={DOMAIN}',
            '--field=requestTlsCertificate=false',
            '--field=generateDkimKeys=false',
        )
        # A default calendar accepts tasks and can't be deleted, so no account may get one.
        configure('Calendar', '--field=defaultHrefName=null')
        # Every test shares one address, and together they pass the limit on requests without credentials.
        configure('Http', '--field=rateLimitAnonymous=null')
        domain_id = json.loads(_admin(container, password, 'query', 'Domain', '--json'))['id']
        yield StalwartServer(f'{origin}/dav/cal/', container, domain_id, password)
    finally:
        _ = _docker('rm', '--force', '--volumes', container)
