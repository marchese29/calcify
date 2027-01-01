"""calcify's HTTP API as a client sees it, and the tasks it leaves on the CalDAV server.

Whatever calcify does wrong is an `AssertionError`, hanging up and answering nonsense included. A failure of the CalDAV
server or the identity provider stays what it was.
"""

import asyncio
import json
from collections.abc import AsyncGenerator, AsyncIterator, Collection, Generator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx2
from pydantic import BaseModel, TypeAdapter, ValidationError

from tests.support.caldav_client import lines_by_uid, object_lines, objects_by_uid, todo_properties
from tests.support.identity_provider import DANA, IdentityProvider, Person

REQUEST_TIMEOUT_SECONDS = 10
EVENT_WITHIN_SECONDS = 5  # after the response
_EVENT_DATA = TypeAdapter(dict[str, object])
JSON_ARRAY = TypeAdapter(list[object])


@contextmanager
def _blaming_calcify(doing: str) -> Generator[None]:
    try:
        yield
    except (httpx2.HTTPError, TimeoutError) as error:
        raise AssertionError(f'calcify failed to {doing}: {error!r}') from error


def parse_json(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError as error:
        raise AssertionError(f'calcify sent what is not JSON: {text!r}') from error


async def request(
    client: httpx2.AsyncClient,
    method: str,
    url: str,
    headers: dict[str, str] | None = None,
    body: dict[str, object] | None = None,
) -> httpx2.Response:
    """`body` is sent as JSON."""
    with _blaming_calcify(f'answer {method} {url}'):
        return await client.request(method, url, headers=headers, json=body)


async def sign_in(
    client: httpx2.AsyncClient, public_url: str, identity_provider: IdentityProvider, person: Person = DANA
) -> str:
    """Sign `client` in from `GET /auth/login`, and return its session cookie as a `name=value` pair."""
    login = await request(client, 'GET', '/auth/login')
    assert login.status_code == 302, login.text
    authorization_url = login.headers.get('location', '')
    assert authorization_url.startswith(f'{identity_provider.issuer}/'), authorization_url

    redirect = identity_provider.authorize(authorization_url, person)
    assert redirect.status_code == 302, redirect.text
    callback_url = redirect.headers['location']
    assert callback_url.startswith(f'{public_url}/auth/oidc/callback?'), callback_url

    signed_in = await request(client, 'GET', callback_url)
    assert signed_in.status_code == 302, signed_in.text
    assert signed_in.headers.get('location') == '/'
    cookies = [c for c in signed_in.headers.get_list('set-cookie') if c.startswith('calcify_session=')]
    assert len(cookies) == 1, signed_in.headers
    pair, *attributes = cookies[0].split(';')
    assert {'httponly', 'samesite=strict'} <= {attribute.strip().lower() for attribute in attributes}, cookies[0]
    return pair


@asynccontextmanager
async def open_events(client: httpx2.AsyncClient) -> AsyncGenerator[httpx2.Response]:
    """`GET /api/events`, left open until the block ends."""
    # The stream is quiet between events, so each wait for one has its own deadline instead of a read timeout.
    stream = client.build_request('GET', '/api/events', timeout=httpx2.Timeout(REQUEST_TIMEOUT_SECONDS, read=None))
    with _blaming_calcify('answer GET /api/events'):
        async with asyncio.timeout(REQUEST_TIMEOUT_SECONDS):
            response = await client.send(stream, stream=True)
    try:
        yield response
    finally:
        await response.aclose()


@dataclass(frozen=True)
class Event:
    name: str
    data: dict[str, object]


def task_removed(list_id: str, uid: str, reason: str) -> Event:
    return Event('task.removed', {'list_id': list_id, 'uid': uid, 'reason': reason})


def _event(lines: list[str]) -> Event:
    match lines:
        case [name, data] if name.startswith('event:') and data.startswith('data:'):
            try:
                payload = _EVENT_DATA.validate_json(data.removeprefix('data:'))
            except ValidationError as error:
                raise AssertionError(f'calcify sent event data that is not a JSON object: {data!r}') from error
            return Event(name.removeprefix('event:').strip(), payload)
        case _:
            raise AssertionError(f'not one event line and one data line: {lines}')


async def read_events(response: httpx2.Response) -> AsyncIterator[Event]:
    """Each event in the stream. Comments are skipped."""
    assert response.status_code == 200, response.status_code
    assert response.headers.get('content-type', '').startswith('text/event-stream'), response.headers
    lines: list[str] = []
    async for line in response.aiter_lines():
        if line.startswith(':'):
            continue
        if line:
            lines.append(line)
        elif lines:
            yield _event(lines)
            lines = []


async def next_event(events: AsyncIterator[Event], within: float = REQUEST_TIMEOUT_SECONDS) -> Event:
    """The next event, which must arrive in `within` seconds. The stream can't be read after a timeout."""
    with _blaming_calcify('send an event'):
        async with asyncio.timeout(within):
            event = await anext(events, None)
    assert event is not None, 'calcify ended the stream'
    return event


async def events_within(events: AsyncIterator[Event], seconds: float) -> list[Event]:
    """Every event that arrives in the next `seconds`, through all of which the stream must stay open.

    The stream can't be read afterwards.
    """
    received: list[Event] = []
    with _blaming_calcify('keep the stream open'):
        try:
            async with asyncio.timeout(seconds):
                async for event in events:
                    received.append(event)
        except TimeoutError:
            return received
        raise AssertionError(f'calcify ended the stream after {received}')


type Streams = tuple[AsyncIterator[Event], AsyncIterator[Event]]
"""A's event stream and B's."""


def deadline_in(seconds: float) -> float:
    """The time `seconds` from now on the loop's clock."""
    return asyncio.get_running_loop().time() + seconds


async def next_event_by(events: AsyncIterator[Event], wait: str, deadline: float) -> Event:
    """The next event, which must arrive by `deadline` on the loop's clock. `wait` names the step in a failure."""
    try:
        return await next_event(events, within=deadline - asyncio.get_running_loop().time())
    except AssertionError as error:
        raise AssertionError(f'{wait}: {error}') from error


async def on_both_by(streams: Streams, wait: str, deadline: float) -> Event:
    """The next event of both streams, the same on each, which both must get by `deadline`."""
    a, b = streams
    on_a = await next_event_by(a, f'{wait} on A', deadline)
    on_b = await next_event_by(b, f'{wait} on B', deadline)
    assert on_a == on_b, f'{wait}: A got {on_a}, B got {on_b}'
    return on_a


async def on_both(streams: Streams, wait: str, seconds: float = EVENT_WITHIN_SECONDS) -> Event:
    """The next event of both streams, the same on each, which both must get within `seconds` from now."""
    return await on_both_by(streams, wait, deadline_in(seconds))


def assert_upserted(event: Event, **fields: object):
    assert event.name == 'task.upserted', event
    missing = fields.keys() - event.data.keys()
    assert not missing, f'no {sorted(missing)} in {event}'
    assert {name: event.data[name] for name in fields} == fields, event


class EventTask(BaseModel):
    """What the steps read of a task in an event."""

    uid: str
    etag: str
    assignee: str | None


class _EventTemplate(BaseModel):
    id: str


class Snapshot(BaseModel):
    """What the steps read of a `snapshot`."""

    members: list[object]
    lists: list[object]
    templates: list[_EventTemplate]
    tasks: list[EventTask]


def parse_snapshot(event: Event) -> Snapshot:
    assert event.name == 'snapshot', event
    try:
        return Snapshot.model_validate(event.data)
    except ValidationError as error:
        raise AssertionError(f'not a snapshot: {event}') from error


def instant(value: object) -> datetime:
    """The time calcify gave, whatever offset it wrote it with."""
    assert isinstance(value, str), value
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise AssertionError(f'not a time: {value!r}') from error
    assert parsed.tzinfo is not None, f'no offset: {value!r}'
    return parsed


async def call(
    client: httpx2.AsyncClient,
    method: str,
    url: str,
    status: int,
    body: dict[str, object] | None = None,
    if_match: str | None = None,
) -> httpx2.Response:
    """A request that calcify must answer with `status`."""
    headers = None if if_match is None else {'If-Match': if_match}
    answer = await request(client, method, url, headers=headers, body=body)
    assert answer.status_code == status, f'{method} {url} gave {answer.status_code}: {answer.text}'
    return answer


def written(answer: httpx2.Response, list_id: str) -> tuple[str, str]:
    """The UID and ETag of a `WriteResult` for a task in this list."""
    match parse_json(answer.text):
        case {'list_id': str(found), 'uid': str(uid), 'etag': str(tag), **others} if found == list_id and not others:
            return uid, tag
        case body:
            raise AssertionError(f'not a write result for a task in {list_id}: {body}')


async def _me(client: httpx2.AsyncClient) -> tuple[str, str]:
    """The signed-in member's id and name."""
    answer = await call(client, 'GET', '/api/me', 200)
    match parse_json(answer.text):
        case {'id': str(member_id), 'name': str(name), **others} if others.keys() <= {'admin'}:
            return member_id, name
        case body:
            raise AssertionError(f'not a member: {body}')


async def sign_in_member(
    client: httpx2.AsyncClient, identity_provider: IdentityProvider, person: Person
) -> tuple[str, str]:
    """Sign in, and return the member's id and name."""
    public_url = str(client.base_url).rstrip('/')
    _ = await sign_in(client, public_url, identity_provider, person)
    return await _me(client)


def object_url(dav: httpx2.Client, calendar: str, uid: str) -> str:
    """Where the server holds the task that calcify wrote or kept."""
    found = objects_by_uid(dav, calendar)
    assert uid in found, f'no object with UID {uid} in {calendar}: {found}'
    return found[uid]


type Lists = dict[str, str]
"""The URL of each task list, by its id."""

type Held = dict[tuple[str, str], dict[str, str]]
"""The properties of tasks on the server, by list id and UID."""


def task_url(dav: httpx2.Client, lists: Lists, list_id: str, uid: str) -> str:
    return object_url(dav, lists[list_id], uid)


def task_lines(dav: httpx2.Client, lists: Lists, list_id: str, uid: str) -> list[str]:
    return object_lines(dav, task_url(dav, lists, list_id, uid))


def held_tasks(dav: httpx2.Client, lists: Lists) -> Held:
    """Every task in the lists."""
    return {
        (list_id, uid): todo_properties(lines)
        for list_id, calendar in lists.items()
        for uid, lines in lines_by_uid(dav, calendar).items()
    }


def status_of(properties: dict[str, str]) -> str:
    return properties.get('STATUS', 'NEEDS-ACTION')


def follow_ups_of(dav: httpx2.Client, lists: Lists, prev_uid: str, known: Collection[str] = ()) -> Held:
    """The tasks that name `prev_uid` as their predecessor, but for those `known`."""
    return {
        (list_id, uid): properties
        for (list_id, uid), properties in held_tasks(dav, lists).items()
        if properties.get('X-CALCIFY-PREV') == prev_uid and uid not in known
    }


class _Action(BaseModel):
    """What the steps read of a template's action."""

    template_id: str
    changes: dict[str, object] | None = None


class Template(BaseModel):
    """What the steps read of a template."""

    id: str
    on_completed: list[_Action]


def parse_as[T: BaseModel](model: type[T], data: object) -> T:
    try:
        return model.model_validate(data)
    except ValidationError as error:
        raise AssertionError(f'calcify sent {data}, which has not the fields of {model.__name__}') from error


async def save_template(
    client: httpx2.AsyncClient,
    streams: Streams,
    wait: str,
    method: str,
    url: str,
    status: int,
    body: dict[str, object],
) -> tuple[Template, dict[str, object]]:
    """Create or change a template, and give it as read and as sent. Both streams must get it as sent."""
    answer = await call(client, method, url, status, body)
    sent = parse_json(answer.text)
    event = await on_both(streams, f'{wait}: template.upserted')
    assert event == Event('template.upserted', sent), event
    return parse_as(Template, sent), sent


async def new_template(client: httpx2.AsyncClient, streams: Streams, wait: str, body: dict[str, object]) -> Template:
    template, _ = await save_template(client, streams, wait, 'POST', '/api/templates', 201, body)
    return template


async def make_instance(
    client: httpx2.AsyncClient,
    streams: Streams,
    wait: str,
    template_id: str,
    body: dict[str, object],
    **fields: object,
) -> tuple[EventTask, Event]:
    """Start a new chain in `home` from a template with `body`, and give the instance and its event."""
    answer = await call(client, 'POST', f'/api/templates/{template_id}/instances', 201, body)
    deadline = deadline_in(EVENT_WITHIN_SECONDS)
    uid, tag = written(answer, 'home')
    return await next_upserted(
        streams,
        f'{wait}: task.upserted for the started instance',
        deadline,
        uid=uid,
        etag=tag,
        list_id='home',
        template_id=template_id,
        prev_uid=None,
        **fields,
    )


async def start_instance(
    client: httpx2.AsyncClient,
    streams: Streams,
    wait: str,
    template_id: str,
    assignee: str | None = None,
) -> tuple[str, Event]:
    """Start a template whose list is `home`, and give the new instance's UID and its event."""
    body: dict[str, object] = {} if assignee is None else {'assignee': assignee}
    task, event = await make_instance(client, streams, wait, template_id, body, assignee=assignee)
    return task.uid, event


async def complete_task(client: httpx2.AsyncClient, streams: Streams, wait: str, uid: str) -> float:
    """Complete a task in `home` through the API, and give the time by which what follows must arrive."""
    answer = await call(client, 'POST', f'/api/lists/home/tasks/{uid}/complete', 200)
    deadline = deadline_in(EVENT_WITHIN_SECONDS)
    _ = written(answer, 'home')
    event = await on_both_by(streams, f'{wait}: task.removed', deadline)
    assert event == task_removed('home', uid, 'completed'), event
    return deadline


async def next_upserted(streams: Streams, wait: str, deadline: float, **fields: object) -> tuple[EventTask, Event]:
    """The next event of both streams, which must be a `task.upserted` with these fields."""
    event = await on_both_by(streams, wait, deadline)
    assert_upserted(event, **fields)
    return parse_as(EventTask, event.data), event


async def skip_task(
    client: httpx2.AsyncClient, streams: Streams, wait: str, list_id: str, uid: str, **following: object
) -> tuple[str, EventTask]:
    """Skip a task, and give its new ETag and the instance that follows it in its list, with the `following` fields."""
    answer = await call(client, 'POST', f'/api/lists/{list_id}/tasks/{uid}/skip', 200)
    deadline = deadline_in(EVENT_WITHIN_SECONDS)
    match parse_json(answer.text):
        case {'list_id': str(found), 'uid': str(skipped), 'etag': str(tag), 'next': next_task, **others} if (
            found == list_id and skipped == uid and not others
        ):
            pass
        case body:
            raise AssertionError(f'{wait}: not the result of skipping {uid}: {body}')
    task, event = await next_upserted(
        streams, f'{wait}: the next instance', deadline, list_id=list_id, prev_uid=uid, **following
    )
    assert next_task == event.data, f'{wait}: next is {next_task}, and the event has {event}'
    removed = await on_both_by(streams, f'{wait}: task.removed', deadline)
    assert removed == task_removed(list_id, uid, 'skipped'), removed
    return tag, task
