"""``GET /api/events``, served by uvicorn with a local copy of an in-memory store behind it."""

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx2
import pytest

from calcify.api import Context, Membership, TemplateCatalog, attach
from calcify.api.session import SESSION_COOKIE
from calcify.api.sign_in_cookie import SIGN_IN_COOKIE
from calcify.api.wire import wire_template
from calcify.app import app
from calcify.db import Identity, NoSuchMember
from calcify.model.changes import Change, ListAdded, ListRemoved, ListUpdated
from calcify.model.config import OidcConfig
from calcify.model.ports import Subscription, TaskFeed
from calcify.model.tasks import Task, TaskList, TaskStatus
from calcify.model.templates import CalendarSchedule, Template
from calcify.state import MAX_PENDING_CHANGES, State, load_state
from tests.support.api import SETTLE_SECONDS, a_template, hold, session_cookie, sign_in
from tests.support.clock import Clock
from tests.support.event_stream import LIMIT_SECONDS, EventStream, is_comment, parse_event, serving, until
from tests.support.identity_provider import DANA, SAM, IdentityProvider, Person
from tests.support.task_store import InMemoryTaskStore

CHORES = TaskList('chores', 'Chores')
ERRANDS = TaskList('errands', 'Errands')
SHORT = 0.05
"""A keep-alive interval that passes many times within a test."""


def task(uid: str, status: TaskStatus = TaskStatus.NEEDS_ACTION, list_id: str = CHORES.id) -> Task:
    return Task(list_id=list_id, uid=uid, etag='', summary=f'Task {uid}', status=status)


class RecordingFeed:
    """Counts subscriptions as they are taken and left."""

    def __init__(self, feed: TaskFeed):
        self._feed = feed
        self.taken = 0
        self.left = 0
        self.on_taken: Callable[[], Awaitable[None]] | None = None
        """Run once a subscription is taken, before its taker sees it."""

    @asynccontextmanager
    async def subscribe(self) -> AsyncGenerator[Subscription]:
        async with self._feed.subscribe() as subscription:
            self.taken += 1
            try:
                if self.on_taken:
                    await self.on_taken()
                yield subscription
            finally:
                self.left += 1


@dataclass
class Calcify:
    """The served app, and the other end of its local copy."""

    context: Context
    store: InMemoryTaskStore
    state: State
    feed: RecordingFeed
    client: httpx2.AsyncClient
    token: str

    async def publish(self, *tasks: Task) -> list[Task]:
        """Writes the tasks as another client would, then syncs."""
        stored = [self.store.put(written) for written in tasks]
        await self.state.sync()
        return stored

    @asynccontextmanager
    async def events(
        self, token: str | None = None, headers: dict[str, str] | None = None
    ) -> AsyncGenerator[EventStream]:
        cookie = session_cookie(token or self.token)
        async with self.client.stream('GET', '/api/events', headers=cookie | (headers or {})) as response:
            yield EventStream(response)


@pytest.fixture
def store() -> InMemoryTaskStore:
    return InMemoryTaskStore([CHORES, ERRANDS])


type Test = Callable[[Calcify], Awaitable[None]]


@pytest.fixture
def run(attached: Context, store: InMemoryTaskStore) -> Callable[..., None]:
    """Runs a test against the served app. Tasks put in the store before this are loaded at the start."""

    def run(test: Test, *, keep_alive_seconds: float = 60):
        async def main():
            state = await load_state(store)
            feed = RecordingFeed(state)
            context = replace(attached, feed=feed, keep_alive_seconds=keep_alive_seconds)
            attach(app, context)
            token = sign_in(context)
            async with serving(app) as url, httpx2.AsyncClient(base_url=url, trust_env=False) as client:
                await test(Calcify(context, store, state, feed, client, token))

        asyncio.run(main())

    return run


def uids(snapshot: Any) -> set[str]:
    return {item['uid'] for item in snapshot['tasks']}


def test_without_a_cookie_nothing_is_subscribed(run: Callable[..., None]):
    async def test(calcify: Calcify):
        response = await calcify.client.get('/api/events')

        assert response.status_code == 401
        assert calcify.feed.taken == 0

    run(test)


def test_a_dead_session_subscribes_to_nothing(run: Callable[..., None], dead_token: str):
    async def test(calcify: Calcify):
        response = await calcify.client.get('/api/events', headers=session_cookie(dead_token))

        assert response.status_code == 401
        assert calcify.feed.taken == 0

    run(test)


def test_a_stream_starts_with_a_snapshot(run: Callable[..., None], attached: Context, store: InMemoryTaskStore):
    _ = attached.database.sign_in(Identity('sub-2', 'Sam'))
    _ = store.put(task('open'))
    _ = store.put(task('errand', list_id=ERRANDS.id))
    _ = store.put(task('done', TaskStatus.COMPLETED))
    _ = store.put(task('skipped', TaskStatus.CANCELLED))

    async def test(calcify: Calcify):
        async with calcify.events() as stream:
            assert stream.response.status_code == 200
            assert stream.response.headers['content-type'] == 'text/event-stream'
            assert stream.response.headers['cache-control'] == 'no-store'
            assert stream.response.headers['x-accel-buffering'] == 'no'
            snapshot = await stream.event()

        assert snapshot.name == 'snapshot'
        assert [member['id'] for member in snapshot.data['members']] == ['dan', 'sam']
        assert [task_list['id'] for task_list in snapshot.data['lists']] == ['chores', 'errands']
        assert uids(snapshot.data) == {'open', 'errand'}

    run(test)


def test_a_snapshot_has_the_timezone_of_the_context(run: Callable[..., None]):
    async def test(calcify: Calcify):
        attach(app, replace(calcify.context, timezone=ZoneInfo('Europe/Paris')))

        async with calcify.events() as stream:
            snapshot = await stream.event()

        assert snapshot.data['timezone'] == 'Europe/Paris'

    run(test)


def test_a_first_date_arrives_as_the_template_upserted(run: Callable[..., None], attached: Context):
    undated = replace(a_template(), schedule=CalendarSchedule('FREQ=DAILY', None))
    attached.database.add_template(undated)

    async def test(calcify: Calcify):
        async with calcify.events() as stream:
            _ = await stream.event()
            dated = await calcify.context.templates.set_first_date(undated, date(2035, 1, 1))
            event = await stream.event()

        assert dated is not None
        assert (event.name, event.data) == ('template.upserted', wire_template(dated).model_dump(mode='json'))
        assert event.data['schedule']['starts'] == '2035-01-01'

    run(test)


def test_each_change_to_the_open_tasks_arrives_as_an_event(run: Callable[..., None], store: InMemoryTaskStore):
    edited, completed, cancelled, deleted = (store.put(task(uid)) for uid in ('edit', 'complete', 'cancel', 'delete'))
    done = store.put(task('done', TaskStatus.COMPLETED))

    async def test(calcify: Calcify):
        async with calcify.events() as stream:
            _ = await stream.event()
            store.remove(CHORES.id, deleted.uid)
            after, added, *_ = await calcify.publish(
                replace(edited, summary='Water the ferns'),
                task('add'),
                replace(completed, status=TaskStatus.COMPLETED),
                replace(cancelled, status=TaskStatus.CANCELLED),
                replace(done, summary='Edited after it was done'),
            )
            events = [await stream.event() for _ in range(5)]
            _ = await calcify.publish(task('last'))
            last = (await stream.event()).data

        upserted = {event.data['uid']: event.data['etag'] for event in events if event.name == 'task.upserted'}
        assert upserted == {'edit': after.etag, 'add': added.etag}
        assert after.etag != edited.etag
        removed = {event.data['uid']: event.data['reason'] for event in events if event.name == 'task.removed'}
        assert removed == {'complete': 'completed', 'cancel': 'skipped', 'delete': 'deleted'}
        assert last['uid'] == 'last'

    run(test)


class ListChangeFeed:
    """A feed whose changes are one of each list change. State publishes none yet."""

    @asynccontextmanager
    async def subscribe(self) -> AsyncGenerator[Subscription]:
        async def changes() -> AsyncGenerator[Change]:
            yield ListAdded(CHORES)
            yield ListUpdated(CHORES, replace(CHORES, name='House'))
            yield ListRemoved(ERRANDS)

        yield Subscription(lists=(), open_tasks=(), changes=changes())


def test_each_list_change_arrives_as_an_event(run: Callable[..., None]):
    async def test(calcify: Calcify):
        attach(app, replace(calcify.context, feed=ListChangeFeed()))

        async with calcify.events() as stream:
            _ = await stream.event()
            events = [await stream.event() for _ in range(3)]

        assert [(event.name, event.data) for event in events] == [
            ('list.upserted', {'id': 'chores', 'name': 'Chores'}),
            ('list.upserted', {'id': 'chores', 'name': 'House'}),
            ('list.removed', {'id': 'errands', 'name': 'Errands'}),
        ]

    run(test)


def test_a_new_connection_starts_over_whatever_it_says_it_saw(run: Callable[..., None], store: InMemoryTaskStore):
    first = store.put(task('first'))

    async def test(calcify: Calcify):
        async with calcify.events() as stream:
            snapshot = await stream.block()
            _ = await calcify.publish(task('second'))
            change = await stream.block()
        store.remove(CHORES.id, first.uid)
        await calcify.state.sync()

        async with calcify.events(headers={'Last-Event-ID': '1'}) as stream:
            fresh = await stream.event()
            _ = await calcify.publish(task('third'))
            following = (await stream.event()).data

        assert not any(line.startswith('id:') for line in snapshot + change)
        assert (fresh.name, uids(fresh.data)) == ('snapshot', {'second'})
        assert following['uid'] == 'third'

    run(test)


def test_every_open_stream_gets_every_change(run: Callable[..., None]):
    async def test(calcify: Calcify):
        async with calcify.events() as one, calcify.events() as other:
            for stream in (one, other):
                _ = await stream.event()
            _ = await calcify.publish(task('a'))
            _ = await calcify.publish(task('b'))

            for stream in (one, other):
                assert [(await stream.event()).data['uid'] for _ in range(2)] == ['a', 'b']

    run(test)


def test_a_change_made_before_the_snapshot_is_read_follows_it_once(run: Callable[..., None]):
    async def test(calcify: Calcify):
        async def change():
            calcify.feed.on_taken = None
            _ = await calcify.publish(task('early'))

        calcify.feed.on_taken = change
        async with calcify.events() as stream:
            snapshot = await stream.event()
            early = (await stream.event()).data
            _ = await calcify.publish(task('late'))
            late = (await stream.event()).data

        assert (snapshot.name, uids(snapshot.data)) == ('snapshot', set[str]())
        assert (early['uid'], late['uid']) == ('early', 'late')

    run(test)


def test_a_quiet_stream_sends_comments_and_stays_open(run: Callable[..., None], attached: Context):
    async def test(calcify: Calcify):
        async with calcify.events() as stream:
            _ = await stream.event()
            for _ in range(3):
                assert is_comment(await stream.block())
            _ = await calcify.publish(task('after'))

            assert (await stream.event()).data['uid'] == 'after'

    assert attached.keep_alive_seconds == 20
    run(test, keep_alive_seconds=SHORT)


def test_comments_come_between_changes_that_arrive_faster(run: Callable[..., None]):
    sent = [str(number) for number in range(60)]

    async def test(calcify: Calcify):
        async def publish():
            for uid in sent:
                _ = await calcify.publish(task(uid))
                await asyncio.sleep(SHORT / 5)

        async with calcify.events() as stream, asyncio.TaskGroup() as group:
            _ = await stream.event()
            _ = group.create_task(publish())
            received: list[str] = []
            comments_between = 0
            while len(received) < len(sent):
                block = await stream.block()
                if not is_comment(block):
                    received.append(parse_event(block).data['uid'])
                elif received:
                    comments_between += 1

        assert received == sent
        assert comments_between >= 3

    run(test, keep_alive_seconds=SHORT)


def test_a_backlog_of_changes_does_not_put_off_the_comments(run: Callable[..., None]):
    # The sync's `SyncFinished` takes the last place in the queue.
    sent = [str(number) for number in range(MAX_PENDING_CHANGES - 1)]

    async def test(calcify: Calcify):
        async with calcify.events() as stream:
            _ = await stream.event()
            # All queued at once, so the stream never has to wait for the next change.
            _ = await calcify.publish(*(task(uid) for uid in sent))
            blocks = [await stream.block()]
            while sum(not is_comment(block) for block in blocks) < len(sent):
                blocks.append(await stream.block())

        events = [position for position, block in enumerate(blocks) if not is_comment(block)]
        assert [parse_event(blocks[position]).data['uid'] for position in events] == sent
        assert any(is_comment(block) for block in blocks[events[0] : events[-1]])

    run(test, keep_alive_seconds=0.001)


@pytest.mark.parametrize('ending', ['logout', 'expiry'])
@pytest.mark.parametrize('flow', ['quiet', 'steady'])
def test_a_stream_ends_once_its_session_does(run: Callable[..., None], clock: Clock, ending: str, flow: str):
    async def test(calcify: Calcify):
        async def publish():
            number = 0
            while True:
                number += 1
                _ = await calcify.publish(task(str(number)))
                await asyncio.sleep(SHORT / 5)

        async with calcify.events() as stream:
            _ = await stream.event()
            publisher = asyncio.create_task(publish()) if flow == 'steady' else None
            if ending == 'logout':
                response = await calcify.client.post('/auth/logout', headers=session_cookie(calcify.token))
                assert response.status_code == 204
            else:
                clock.now += timedelta(days=90).total_seconds()
            _ = await stream.rest()
            if publisher:
                _ = publisher.cancel()
        await until(lambda: calcify.feed.left == 1)

    run(test, keep_alive_seconds=SHORT)


def test_logout_leaves_the_members_other_streams_open(run: Callable[..., None]):
    async def test(calcify: Calcify):
        other = sign_in(calcify.context)
        async with calcify.events() as ending, calcify.events(other) as staying:
            _ = await ending.event()
            _ = await staying.event()
            _ = await calcify.client.post('/auth/logout', headers=session_cookie(calcify.token))
            _ = await ending.rest()
            # Past another check of its session.
            for _ in range(3):
                assert is_comment(await staying.block())
            _ = await calcify.publish(task('after'))

            assert (await staying.event()).data['uid'] == 'after'

    run(test, keep_alive_seconds=SHORT)


def test_the_response_ends_when_the_changes_do(run: Callable[..., None]):
    async def test(calcify: Calcify):
        async with calcify.events() as stream:
            _ = await stream.event()
            # One more than a subscriber may fall behind, so the local copy ends its changes.
            _ = await calcify.publish(*(task(str(number)) for number in range(MAX_PENDING_CHANGES + 1)))

            assert await stream.rest() == []
        await until(lambda: calcify.feed.left == 1)

        async with calcify.events() as stream:
            snapshot = await stream.event()

        assert (snapshot.name, len(snapshot.data['tasks'])) == ('snapshot', MAX_PENDING_CHANGES + 1)

    run(test)


def test_leaving_a_quiet_stream_releases_its_subscription(run: Callable[..., None]):
    async def test(calcify: Calcify):
        async with calcify.events() as stream:
            _ = await stream.event()
            assert (calcify.feed.taken, calcify.feed.left) == (1, 0)

        # Sooner than the keep-alive, and with no change to send.
        await until(lambda: calcify.feed.left == 1)

    run(test, keep_alive_seconds=LIMIT_SECONDS * 6)


@pytest.mark.parametrize('flow', ['quiet', 'steady'])
def test_a_stream_ends_once_calcify_is_stopping(run: Callable[..., None], flow: str):
    async def test(calcify: Calcify):
        async def publish():
            number = 0
            while True:
                number += 1
                _ = await calcify.publish(task(str(number)))
                await asyncio.sleep(SHORT / 5)

        async with calcify.events() as stream:
            _ = await stream.event()
            publisher = asyncio.create_task(publish()) if flow == 'steady' else None
            if publisher:
                _ = await stream.event()
            calcify.context.stopping.set()
            # Raises if the response doesn't end properly, and times out well before the keep-alive.
            _ = await stream.rest()
            if publisher:
                _ = publisher.cancel()
        await until(lambda: calcify.feed.left == 1)

    run(test, keep_alive_seconds=LIMIT_SECONDS * 6)


def test_a_stream_opened_while_stopping_ends_by_itself(run: Callable[..., None]):
    async def test(calcify: Calcify):
        calcify.context.stopping.set()

        async with calcify.events() as stream:
            snapshot = await stream.event()
            assert await stream.rest() == []

        assert snapshot.name == 'snapshot'
        await until(lambda: calcify.feed.left == 1)

    run(test, keep_alive_seconds=LIMIT_SECONDS * 6)


JOINED_SAM = {'id': SAM.preferred_username, 'name': SAM.name}
MARKER = {'id': 'dan', 'name': 'Marker'}


def use_provider(calcify: Calcify, provider: IdentityProvider):
    """Attach again, signing in through ``provider``."""
    oidc = OidcConfig(provider.issuer, provider.client_id, provider.client_secret)
    attach(app, replace(calcify.context, oidc=oidc))


type Finish = Callable[[], Coroutine[Any, Any, httpx2.Response]]


async def start_sign_in(calcify: Calcify, provider: IdentityProvider, person: Person) -> Finish:
    """Signs in at the provider. The call returned asks the served app's callback, and gives its response.

    Cookies are passed by hand, as the client sends no ``Secure`` cookie over http.
    """
    login = await calcify.client.get('/auth/login')
    callback = urlsplit(provider.authorize(login.headers['location'], person).headers['location'])
    cookie = f'{SIGN_IN_COOKIE}={login.cookies[SIGN_IN_COOKIE]}'

    async def finish() -> httpx2.Response:
        return await calcify.client.get(f'{callback.path}?{callback.query}', headers={'Cookie': cookie})

    return finish


async def provider_sign_in(calcify: Calcify, provider: IdentityProvider, person: Person) -> str:
    response = await (await start_sign_in(calcify, provider, person))()
    assert (response.status_code, response.headers.get('location')) == (302, '/'), response.text
    return response.cookies[SESSION_COOKIE]


async def told_before_the_marker(calcify: Calcify, stream: EventStream) -> list[tuple[str, Any]]:
    """Renames ``dan``, and gives the events that arrive before that one."""
    _ = await calcify.context.membership.rename('dan', MARKER['name'])
    told: list[tuple[str, Any]] = []
    while (event := await stream.event()).data != MARKER:
        told.append((event.name, event.data))
    return told


async def assert_told_once(calcify: Calcify, response: httpx2.Response):
    """The joined member is in the snapshot or in exactly one ``member.upserted`` before the marker."""
    try:
        stream = EventStream(response)
        snapshot = await stream.event()
        told = await told_before_the_marker(calcify, stream)
    finally:
        await response.aclose()

    in_snapshot = JOINED_SAM in snapshot.data['members']
    assert (in_snapshot, told) in [(True, []), (False, [('member.upserted', JOINED_SAM)])]


def test_a_first_sign_in_reaches_the_open_streams(run: Callable[..., None], identity_provider: IdentityProvider):
    async def test(calcify: Calcify):
        use_provider(calcify, identity_provider)
        dana = await provider_sign_in(calcify, identity_provider, DANA)

        async with calcify.events(dana) as stream:
            _ = await stream.event()
            _ = await provider_sign_in(calcify, identity_provider, SAM)
            joined = await stream.event()

        assert (joined.name, joined.data) == ('member.upserted', JOINED_SAM)

    run(test)


def test_a_sign_in_by_a_current_member_sends_nothing(run: Callable[..., None], identity_provider: IdentityProvider):
    async def test(calcify: Calcify):
        use_provider(calcify, identity_provider)
        _ = await provider_sign_in(calcify, identity_provider, SAM)

        async with calcify.events() as stream:
            _ = await stream.event()
            _ = await provider_sign_in(calcify, identity_provider, SAM)

            assert await told_before_the_marker(calcify, stream) == []

    run(test)


def test_a_rename_reaches_every_stream(run: Callable[..., None]):
    async def test(calcify: Calcify):
        async with calcify.events() as one, calcify.events() as other:
            for stream in (one, other):
                _ = await stream.event()
            _ = await calcify.context.membership.rename('dan', 'Daniel')

            for stream in (one, other):
                renamed = await stream.event()
                assert (renamed.name, renamed.data) == ('member.upserted', {'id': 'dan', 'name': 'Daniel'})

    run(test)


def test_a_removal_is_told_to_the_others_and_ends_the_members_own_streams(run: Callable[..., None]):
    async def test(calcify: Calcify):
        sam = calcify.context.database.sign_in(Identity('sub-2', 'Sam')).token

        async with calcify.events() as staying, calcify.events(sam) as ending:
            for stream in (staying, ending):
                _ = await stream.event()
            _ = await calcify.context.membership.remove('sam')
            removed = await staying.event()

            assert (removed.name, removed.data) == ('member.removed', {'id': 'sam', 'name': 'Sam'})
            assert await ending.rest() == []

    run(test, keep_alive_seconds=LIMIT_SECONDS * 6)


def test_a_removed_member_who_signs_in_again_is_upserted(run: Callable[..., None], identity_provider: IdentityProvider):
    async def test(calcify: Calcify):
        use_provider(calcify, identity_provider)
        _ = await provider_sign_in(calcify, identity_provider, SAM)
        _ = await calcify.context.membership.rename('sam', 'Sammy')
        _ = await calcify.context.membership.remove('sam')

        async with calcify.events() as stream:
            _ = await stream.event()
            _ = await provider_sign_in(calcify, identity_provider, SAM)
            back = await stream.event()

        assert (back.name, back.data) == ('member.upserted', {'id': 'sam', 'name': 'Sammy'})

    run(test)


def test_a_snapshot_has_the_members_as_changed_before_it(run: Callable[..., None], attached: Context):
    _ = attached.database.sign_in(Identity('sub-2', 'Sam'))
    _ = attached.database.sign_in(Identity('sub-3', 'Ana'))

    async def test(calcify: Calcify):
        _ = await calcify.context.membership.rename('ana', 'Anna')
        _ = await calcify.context.membership.remove('sam')

        async with calcify.events() as stream:
            snapshot = await stream.event()
            told = await told_before_the_marker(calcify, stream)

        assert snapshot.data['members'] == [{'id': 'ana', 'name': 'Anna'}, {'id': 'dan', 'name': 'Dan'}]
        assert told == []

    run(test)


def test_a_join_while_the_snapshot_is_read_is_not_missed(
    run: Callable[..., None], identity_provider: IdentityProvider, monkeypatch: pytest.MonkeyPatch
):
    async def test(calcify: Calcify):
        use_provider(calcify, identity_provider)
        finish = await start_sign_in(calcify, identity_provider, SAM)
        reached, release = hold(monkeypatch, calcify.context.database, 'members')
        request = calcify.client.build_request('GET', '/api/events', headers=session_cookie(calcify.token))

        opening = asyncio.create_task(calcify.client.send(request, stream=True))
        await until(reached.is_set)
        joining = asyncio.create_task(finish())
        _ = await asyncio.wait((joining,), timeout=SETTLE_SECONDS)
        release.set()
        joined = await joining
        assert (joined.status_code, joined.headers['location']) == (302, '/')
        await assert_told_once(calcify, await opening)

    run(test)


def test_a_join_in_flight_when_a_stream_opens_is_not_repeated(
    run: Callable[..., None], identity_provider: IdentityProvider, monkeypatch: pytest.MonkeyPatch
):
    async def test(calcify: Calcify):
        use_provider(calcify, identity_provider)
        finish = await start_sign_in(calcify, identity_provider, SAM)
        reached, release = hold(monkeypatch, calcify.context.database, 'sign_in')
        request = calcify.client.build_request('GET', '/api/events', headers=session_cookie(calcify.token))

        joining = asyncio.create_task(finish())
        await until(reached.is_set)
        opening = asyncio.create_task(calcify.client.send(request, stream=True))
        _ = await asyncio.wait((opening,), timeout=SETTLE_SECONDS)
        release.set()
        joined = await joining
        assert (joined.status_code, joined.headers['location']) == (302, '/')
        await assert_told_once(calcify, await opening)

    run(test)


def test_a_failed_sign_in_sends_nothing(
    run: Callable[..., None], identity_provider: IdentityProvider, monkeypatch: pytest.MonkeyPatch
):
    async def test(calcify: Calcify):
        def fail(_identity: Identity) -> None:
            raise OSError('the disk is gone')

        use_provider(calcify, identity_provider)
        finish = await start_sign_in(calcify, identity_provider, SAM)
        monkeypatch.setattr(calcify.context.database, 'sign_in', fail)

        async with calcify.events() as stream:
            _ = await stream.event()
            response = await finish()

            assert (response.status_code, response.headers['location']) == (302, '/sign-in-failed.html')
            assert await told_before_the_marker(calcify, stream) == []

    run(test)


@pytest.mark.parametrize('member_id', ['nobody', 'sam'])
def test_a_change_to_no_current_member_sends_nothing(run: Callable[..., None], attached: Context, member_id: str):
    _ = attached.database.sign_in(Identity('sub-2', 'Sam'))
    _ = attached.database.remove_member('sam')

    async def test(calcify: Calcify):
        async with calcify.events() as stream:
            _ = await stream.event()
            with pytest.raises(NoSuchMember):
                _ = await calcify.context.membership.rename(member_id, 'Sammy')
            with pytest.raises(NoSuchMember):
                _ = await calcify.context.membership.remove(member_id)

            assert await told_before_the_marker(calcify, stream) == []

    run(test)


def test_leaving_a_stream_releases_its_member_subscription(run: Callable[..., None]):
    async def test(calcify: Calcify):
        async with calcify.events() as stream:
            _ = await stream.event()
            assert calcify.context.membership.subscriber_count == 1

        await until(lambda: calcify.context.membership.subscriber_count == 0)

    run(test, keep_alive_seconds=LIMIT_SECONDS * 6)


def test_the_response_ends_when_the_member_changes_do(run: Callable[..., None]):
    async def test(calcify: Calcify):
        # The first change is already too many.
        membership = Membership(calcify.context.database, max_pending=0)
        attach(app, replace(calcify.context, membership=membership))

        async with calcify.events() as stream:
            _ = await stream.event()
            _ = await membership.rename('dan', 'Daniel')

            assert await stream.rest() == []
        await until(lambda: calcify.feed.left == 1)

        async with calcify.events() as stream:
            snapshot = await stream.event()

        assert snapshot.data['members'] == [{'id': 'dan', 'name': 'Daniel'}]

    run(test, keep_alive_seconds=LIMIT_SECONDS * 6)


def test_a_failure_to_read_the_members_is_a_500(run: Callable[..., None], monkeypatch: pytest.MonkeyPatch):
    async def test(calcify: Calcify):
        def fail() -> None:
            raise OSError('the disk is gone')

        monkeypatch.setattr(calcify.context.database, 'members', fail)

        response = await calcify.client.get('/api/events', headers=session_cookie(calcify.token))

        assert response.status_code == 500
        assert calcify.feed.taken == calcify.feed.left

    run(test)


def shown(template: Template) -> Any:
    """The template as a client reads it."""
    return wire_template(template).model_dump(mode='json')


def test_a_snapshot_has_every_stored_template(run: Callable[..., None], attached: Context):
    water, bins = a_template('water', 'Water the plants'), a_template('bins')
    attached.database.add_template(water)
    attached.database.add_template(bins)

    async def test(calcify: Calcify):
        async with calcify.events() as stream:
            snapshot = await stream.event()

        assert snapshot.data['templates'] == [shown(bins), shown(water)]

    run(test)


def test_each_template_change_reaches_every_stream_once(run: Callable[..., None]):
    added = a_template()
    renamed = replace(added, summary='Bins')

    async def test(calcify: Calcify):
        catalog = calcify.context.templates
        async with calcify.events() as one, calcify.events() as other:
            for stream in (one, other):
                _ = await stream.event()
            await catalog.add(added)
            _ = await catalog.change(
                added.id, lambda held: replace(held, summary=renamed.summary), change_open_instances=False
            )
            await catalog.remove(added.id)
            # Whatever follows the removal, so that nothing was sent twice.
            await catalog.add(added)

            for stream in (one, other):
                events = [await stream.event() for _ in range(4)]
                assert [(event.name, event.data) for event in events] == [
                    ('template.upserted', shown(added)),
                    ('template.upserted', shown(renamed)),
                    ('template.removed', shown(renamed)),
                    ('template.upserted', shown(added)),
                ]

    run(test)


def test_a_template_added_while_the_snapshot_is_read_follows_it(
    run: Callable[..., None], monkeypatch: pytest.MonkeyPatch
):
    async def test(calcify: Calcify):
        reached, release = hold(monkeypatch, calcify.context.database, 'templates')
        request = calcify.client.build_request('GET', '/api/events', headers=session_cookie(calcify.token))

        opening = asyncio.create_task(calcify.client.send(request, stream=True))
        await until(reached.is_set)
        adding = asyncio.create_task(calcify.context.templates.add(a_template()))
        _ = await asyncio.wait((adding,), timeout=SETTLE_SECONDS)
        release.set()
        await adding
        response = await opening
        try:
            stream = EventStream(response)
            snapshot = await stream.event()
            added = await stream.event()
        finally:
            await response.aclose()

        assert snapshot.data['templates'] == []
        assert (added.name, added.data) == ('template.upserted', shown(a_template()))

    run(test)


def test_a_template_being_added_as_a_stream_opens_is_only_in_the_snapshot(
    run: Callable[..., None], monkeypatch: pytest.MonkeyPatch
):
    async def test(calcify: Calcify):
        reached, release = hold(monkeypatch, calcify.context.database, 'add_template')
        request = calcify.client.build_request('GET', '/api/events', headers=session_cookie(calcify.token))

        adding = asyncio.create_task(calcify.context.templates.add(a_template()))
        await until(reached.is_set)
        opening = asyncio.create_task(calcify.client.send(request, stream=True))
        _ = await asyncio.wait((opening,), timeout=SETTLE_SECONDS)
        release.set()
        await adding
        response = await opening
        try:
            stream = EventStream(response)
            snapshot = await stream.event()
            await calcify.context.templates.remove('bins')
            following = await stream.event()
        finally:
            await response.aclose()

        assert snapshot.data['templates'] == [shown(a_template())]
        assert following.name == 'template.removed'

    run(test)


def test_leaving_a_stream_releases_its_template_subscription(run: Callable[..., None]):
    async def test(calcify: Calcify):
        async with calcify.events() as stream:
            _ = await stream.event()
            assert calcify.context.templates.subscriber_count == 1

        await until(lambda: calcify.context.templates.subscriber_count == 0)

    run(test, keep_alive_seconds=LIMIT_SECONDS * 6)


def test_without_a_live_session_no_templates_are_subscribed(
    run: Callable[..., None], dead_token: str, monkeypatch: pytest.MonkeyPatch
):
    async def test(calcify: Calcify):
        def fail() -> None:
            raise AssertionError('subscribing reads the templates')

        monkeypatch.setattr(calcify.context.database, 'templates', fail)

        for headers in ({}, session_cookie(dead_token)):
            response = await calcify.client.get('/api/events', headers=headers)

            assert response.status_code == 401

    run(test)


def test_the_response_ends_when_the_template_changes_do(run: Callable[..., None]):
    async def test(calcify: Calcify):
        # The first change is already too many.
        catalog = TemplateCatalog(calcify.context.database, max_pending=0)
        attach(app, replace(calcify.context, templates=catalog))

        async with calcify.events() as stream:
            _ = await stream.event()
            await catalog.add(a_template())

            assert await stream.rest() == []
        await until(lambda: calcify.feed.left == 1)

    run(test, keep_alive_seconds=LIMIT_SECONDS * 6)
