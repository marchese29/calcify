"""What the store does when a list is made, renamed, deleted or made again while it is open."""

import asyncio
from collections.abc import Iterable
from dataclasses import replace
from urllib.parse import urljoin, urlsplit

import httpx2
import pytest

from calcify.model.ports import Conflict, DeltaSync, FullSync, NotFound, StoreError
from calcify.model.tasks import ListId, Task, TaskList
from calcify.store import open_store
from tests.support.account import TIMEZONE, account_config, put_task
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import delete_calendar, make_calendar, objects_by_uid, rename_calendar
from tests.support.stand_in import Proxy, Reply, serving


def _ids(lists: Iterable[TaskList]) -> set[ListId]:
    return {task_list.id for task_list in lists}


def _is_empty(result: FullSync | DeltaSync) -> bool:
    return isinstance(result, DeltaSync) and (result.upserted, result.removed) == ((), ())


def test_list_made_after_the_first_lookup_is_found_and_loaded(caldav_server: CalDavAccount, client: httpx2.Client):
    _ = make_calendar(client, 'chores')

    async def run():
        async with open_store(account_config(caldav_server), TIMEZONE) as store:
            assert _ids(await store.lists()) == {'chores'}
            errands = make_calendar(client, 'errands')
            put_task(client, f'{errands}a.ics', 'a')

            assert _ids(await store.lists()) == {'chores', 'errands'}
            assert [task.uid for task in (await store.load('errands')).tasks] == ['a']

    asyncio.run(run())


def test_renamed_list_keeps_its_id_and_its_token(caldav_server: CalDavAccount, client: httpx2.Client):
    chores = make_calendar(client, 'chores', name='Chores')
    put_task(client, f'{chores}a.ics', 'a')

    async def run():
        async with open_store(account_config(caldav_server), TIMEZONE) as store:
            token = (await store.load('chores')).token
            rename_calendar(client, chores, 'Housework')

            assert await store.lists() == (TaskList('chores', 'Housework'),)
            assert _is_empty(await store.sync('chores', token))

    asyncio.run(run())


def test_deleted_list_is_gone_for_reads_and_writes(caldav_server: CalDavAccount, client: httpx2.Client):
    _ = make_calendar(client, 'stays')
    chores = make_calendar(client, 'chores')
    put_task(client, f'{chores}a.ics', 'a')

    async def run():
        async with open_store(account_config(caldav_server), TIMEZONE) as store:
            loaded = await store.load('chores')
            [task] = loaded.tasks
            delete_calendar(client, chores)

            assert _ids(await store.lists()) == {'stays'}
            with pytest.raises(StoreError):
                _ = await store.load('chores')
            with pytest.raises(StoreError):
                _ = await store.sync('chores', loaded.token)
            with pytest.raises(NotFound):
                _ = await store.create(Task('chores', 'b', '', 'b'))
            with pytest.raises(NotFound):
                _ = await store.update(replace(task, summary='Changed'))
            with pytest.raises(NotFound):
                await store.delete(task)

    asyncio.run(run())


def test_list_made_again_at_the_same_url_is_loaded_afresh(caldav_server: CalDavAccount, client: httpx2.Client):
    _ = make_calendar(client, 'stays')
    chores = make_calendar(client, 'chores')
    put_task(client, f'{chores}old.ics', 'old')

    async def run():
        async with open_store(account_config(caldav_server), TIMEZONE) as store:
            [old] = (await store.load('chores')).tasks
            delete_calendar(client, chores)
            _ = await store.lists()
            _ = make_calendar(client, 'chores')
            put_task(client, f'{chores}new.ics', 'new')
            _ = await store.lists()

            loaded = await store.load('chores')
            assert [task.uid for task in loaded.tasks] == ['new']
            assert _is_empty(await store.sync('chores', loaded.token))
            with pytest.raises(Conflict):
                _ = await store.update(replace(old, summary='Changed'))
            with pytest.raises(Conflict):
                await store.delete(old)
            _ = await store.create(Task('chores', 'old', '', 'old'))
            assert 'old' in objects_by_uid(client, chores)

    asyncio.run(run())


def test_deleting_a_list_does_not_disturb_another(caldav_server: CalDavAccount, client: httpx2.Client):
    errands = make_calendar(client, 'errands')
    chores = make_calendar(client, 'chores')
    put_task(client, f'{errands}a.ics', 'a')

    async def run():
        async with open_store(account_config(caldav_server), TIMEZONE) as store:
            loaded = await store.load('errands')
            [task] = loaded.tasks
            _ = await store.load('chores')
            delete_calendar(client, chores)
            _ = await store.lists()

            assert _is_empty(await store.sync('errands', loaded.token))
            assert (await store.update(replace(task, summary='Changed'))).summary == 'Changed'

    asyncio.run(run())


def test_failed_lookup_loses_nothing_the_reads_can_show(caldav_server: CalDavAccount, client: httpx2.Client):
    chores = make_calendar(client, 'chores')
    put_task(client, f'{chores}a.ics', 'a')
    put_task(client, f'{chores}b.ics', 'b')

    with httpx2.Client(base_url=caldav_server.url, trust_env=False) as upstream, serving(Proxy(upstream)) as proxy:
        config = replace(account_config(caldav_server), url=urljoin(proxy.url, urlsplit(caldav_server.url).path))

        async def run():
            async with open_store(config, TIMEZONE) as store:
                token = (await store.load('chores')).token
                proxy.intercept = lambda _: Reply(500, 'broken', 'text/plain')
                with pytest.raises(StoreError):
                    _ = await store.lists()
                proxy.intercept = lambda _: None
                put_task(client, f'{chores}a.ics', 'a', 'SUMMARY:Changed')

                delta = await store.sync('chores', token)

                assert isinstance(delta, DeltaSync)
                assert [(task.uid, task.summary) for task in delta.upserted] == [('a', 'Changed')]
                assert delta.removed == ()

        asyncio.run(run())
