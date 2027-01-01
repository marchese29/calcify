"""The in-memory `WritableTaskStore` that other tests build against."""

import asyncio
from collections.abc import Callable, Coroutine
from dataclasses import replace

import pytest

from calcify.model.ports import (
    Conflict,
    DeltaSync,
    FullSync,
    NotFound,
    StoreError,
    SyncToken,
    TaskStore,
    WritableTaskStore,
)
from calcify.model.tasks import ListId, Task, TaskList, TaskStatus
from tests.support.task_store import InMemoryTaskStore

CHORES = TaskList('chores', 'Chores')
ERRANDS = TaskList('errands', 'Errands')


@pytest.fixture
def store() -> InMemoryTaskStore:
    return InMemoryTaskStore([CHORES, ERRANDS])


def _task(uid: str, summary: str = 'Water plants', list_id: ListId = CHORES.id) -> Task:
    return Task(list_id=list_id, uid=uid, etag='', summary=summary)


def _load(store: TaskStore, list_id: ListId = CHORES.id) -> FullSync:
    return asyncio.run(store.load(list_id))


def _delta(store: TaskStore, token: SyncToken) -> DeltaSync:
    result = asyncio.run(store.sync(CHORES.id, token))
    assert isinstance(result, DeltaSync)
    return result


def test_lists_and_load_give_what_was_put(store: InMemoryTaskStore):
    stored = (
        store.put(_task('open')),
        store.put(Task(CHORES.id, 'done', '', 'Bins', status=TaskStatus.COMPLETED)),
        store.put(Task(CHORES.id, 'skipped', '', 'Mop', status=TaskStatus.CANCELLED)),
    )
    _ = store.put(_task('elsewhere', list_id=ERRANDS.id))

    assert asyncio.run(store.lists()) == (CHORES, ERRANDS)
    assert _load(store).tasks == stored


def test_every_put_gives_a_new_etag(store: InMemoryTaskStore):
    first = store.put(_task('a'))
    second = store.put(first)

    assert first.etag
    assert second.etag != first.etag


def test_a_moved_task_is_in_the_other_list_at_the_same_etag(store: InMemoryTaskStore):
    stored = store.put(_task('a'))

    store.move(stored, ERRANDS.id)

    assert _load(store).tasks == ()
    assert _load(store, ERRANDS.id).tasks == (replace(stored, list_id=ERRANDS.id),)


def test_sync_without_changes_is_empty(store: InMemoryTaskStore):
    _ = store.put(_task('a'))

    first = _delta(store, _load(store).token)
    second = _delta(store, first.token)

    assert (first.upserted, first.removed) == ((), ())
    assert (second.upserted, second.removed) == ((), ())


def test_sync_reports_an_add_an_edit_and_a_removal(store: InMemoryTaskStore):
    edited = store.put(_task('edited'))
    _ = store.put(_task('deleted'))
    _ = store.put(_task('untouched'))
    token = _load(store).token

    added = store.put(_task('added'))
    changed = store.put(_task('edited', 'Water the ferns'))
    store.remove(CHORES.id, 'deleted')

    assert changed.etag != edited.etag
    first = _delta(store, token)
    repeated = _delta(store, token)
    for delta in (first, repeated):
        assert set(delta.upserted) == {added, changed}
        assert delta.removed == ('deleted',)

    after = _delta(store, first.token)
    assert (after.upserted, after.removed) == ((), ())


def test_sync_reports_only_where_each_task_ended_up(store: InMemoryTaskStore):
    _ = store.put(_task('twice'))
    _ = store.put(_task('returned'))
    token = _load(store).token

    _ = store.put(_task('twice', 'First edit'))
    twice = store.put(_task('twice', 'Second edit'))
    _ = store.put(_task('brief'))
    store.remove(CHORES.id, 'brief')
    store.remove(CHORES.id, 'returned')
    returned = store.put(_task('returned'))
    delta = _delta(store, token)

    assert sorted(delta.upserted, key=lambda task: task.uid) == [returned, twice]
    assert delta.removed == ()


def _token_from_another_instance(_: InMemoryTaskStore) -> SyncToken:
    return _load(InMemoryTaskStore([CHORES])).token


def _token_for_another_list(store: InMemoryTaskStore) -> SyncToken:
    return _load(store, ERRANDS.id).token


def _made_up_token(_: InMemoryTaskStore) -> SyncToken:
    return 'made-up'


def _refused_token(store: InMemoryTaskStore) -> SyncToken:
    token = _load(store).token
    store.refuse_tokens()
    return token


@pytest.mark.parametrize(
    'unusable_token', [_token_from_another_instance, _token_for_another_list, _made_up_token, _refused_token]
)
def test_sync_reloads_for_a_token_it_cannot_use(
    store: InMemoryTaskStore, unusable_token: Callable[[InMemoryTaskStore], SyncToken]
):
    stored = store.put(_task('a'))

    result = asyncio.run(store.sync(CHORES.id, unusable_token(store)))

    assert isinstance(result, FullSync)
    assert result.tasks == (stored,)
    assert _delta(store, result.token).upserted == ()


def test_an_unreachable_store_raises_until_it_is_reachable(store: InMemoryTaskStore):
    _ = store.put(_task('gone'))
    token = _load(store).token

    store.reachable = False
    added = store.put(_task('added'))
    store.remove(CHORES.id, 'gone')
    for call in (store.lists(), store.load(CHORES.id), store.sync(CHORES.id, token)):
        with pytest.raises(StoreError):
            _ = asyncio.run(call)

    store.reachable = True
    delta = _delta(store, token)

    assert delta.upserted == (added,)
    assert delta.removed == ('gone',)


def test_an_added_list_is_listed_and_loads(store: InMemoryTaskStore):
    garden = TaskList('garden', 'Garden')

    store.add_list(garden)

    assert asyncio.run(store.lists()) == (CHORES, ERRANDS, garden)
    assert _load(store, garden.id).tasks == ()


def test_a_renamed_list_keeps_its_id_and_tasks(store: InMemoryTaskStore):
    stored = store.put(_task('a'))

    store.rename_list(CHORES.id, 'Housework')

    assert asyncio.run(store.lists()) == (TaskList(CHORES.id, 'Housework'), ERRANDS)
    assert _load(store).tasks == (stored,)


def test_a_removed_list_is_unknown(store: InMemoryTaskStore):
    token = _load(store).token

    store.remove_list(CHORES.id)

    assert asyncio.run(store.lists()) == (ERRANDS,)
    for call in (store.load(CHORES.id), store.sync(CHORES.id, token)):
        with pytest.raises(StoreError):
            _ = asyncio.run(call)


def test_an_unknown_list_raises(store: InMemoryTaskStore):
    token = _load(store).token

    for call in (store.load('nope'), store.sync('nope', token)):
        with pytest.raises(StoreError):
            _ = asyncio.run(call)


def _create(store: WritableTaskStore, task: Task) -> Task:
    return asyncio.run(store.create(task))


def _update(store: WritableTaskStore, task: Task) -> Task:
    return asyncio.run(store.update(task))


def _delete(store: WritableTaskStore, task: Task):
    asyncio.run(store.delete(task))


def _writes(store: WritableTaskStore, task: Task) -> tuple[Coroutine[object, object, object], ...]:
    return store.create(task), store.update(task), store.delete(task)


def test_it_is_a_writable_store(store: InMemoryTaskStore):
    writable: WritableTaskStore = store

    assert asyncio.run(writable.lists()) == (CHORES, ERRANDS)


def test_create_stores_the_task_with_a_new_etag(store: InMemoryTaskStore):
    given = replace(_task('a'), etag='"given"')

    created = _create(store, given)

    assert created.etag not in ('', given.etag)
    assert created == replace(given, etag=created.etag)
    assert _load(store).tasks == (created,)


def test_create_of_a_held_uid_is_a_conflict(store: InMemoryTaskStore):
    stored = store.put(_task('a'))

    with pytest.raises(Conflict):
        _ = _create(store, _task('a', 'Another'))

    assert _load(store).tasks == (stored,)


def test_create_ignores_the_given_etag():
    created = [_create(InMemoryTaskStore([CHORES]), replace(_task('a'), etag=etag)) for etag in ('', '"1"', 'nonsense')]

    assert created == [created[0]] * 3


def test_update_at_the_held_etag_stores_the_task(store: InMemoryTaskStore):
    stored = store.put(_task('a'))

    updated = _update(store, replace(stored, summary='Water the ferns'))

    assert updated.etag != stored.etag
    assert updated == replace(stored, summary='Water the ferns', etag=updated.etag)
    assert _load(store).tasks == (updated,)


def test_update_at_a_stale_etag_or_of_an_unheld_task_is_a_conflict(store: InMemoryTaskStore):
    stale = store.put(_task('a'))
    held = store.put(_task('a', 'Edited elsewhere'))

    for task in (replace(stale, summary='Mine'), replace(held, uid='unknown')):
        with pytest.raises(Conflict):
            _ = _update(store, task)

    assert _load(store).tasks == (held,)


def test_delete_at_the_held_etag_removes_the_task(store: InMemoryTaskStore):
    stored = store.put(_task('a'))

    _delete(store, stored)

    assert _load(store).tasks == ()


def test_delete_at_a_stale_etag_or_of_a_removed_task_is_a_conflict(store: InMemoryTaskStore):
    stale = store.put(_task('a'))
    held = store.put(_task('a', 'Edited elsewhere'))
    removed = store.put(_task('removed'))
    store.remove(CHORES.id, removed.uid)

    for task in (stale, removed):
        with pytest.raises(Conflict):
            _delete(store, task)

    assert _load(store).tasks == (held,)


def test_writes_to_an_unknown_or_removed_list_are_not_found(store: InMemoryTaskStore):
    stored = store.put(_task('a'))
    store.remove_list(CHORES.id)

    for task in (stored, replace(stored, list_id='nope')):
        for call in _writes(store, task):
            with pytest.raises(NotFound):
                _ = asyncio.run(call)
        with pytest.raises(StoreError):
            _ = _load(store, task.list_id)


def test_writes_to_an_unreachable_store_raise_and_change_nothing(store: InMemoryTaskStore):
    stored = store.put(_task('a'))
    store.reachable = False

    for task in (stored, _task('new'), replace(stored, list_id='nope')):
        for call in _writes(store, task):
            with pytest.raises(StoreError):
                _ = asyncio.run(call)

    store.reachable = True
    assert _load(store).tasks == (stored,)


def test_sync_reports_a_created_task(store: InMemoryTaskStore):
    token = _load(store).token

    created = _create(store, _task('a'))
    delta = _delta(store, token)

    assert (delta.upserted, delta.removed) == ((created,), ())


def test_sync_reports_an_updated_task(store: InMemoryTaskStore):
    stored = store.put(_task('a'))
    token = _load(store).token

    updated = _update(store, replace(stored, summary='Water the ferns'))
    delta = _delta(store, token)

    assert (delta.upserted, delta.removed) == ((updated,), ())


def test_sync_reports_a_delete_once(store: InMemoryTaskStore):
    stored = store.put(_task('a'))
    token = _load(store).token

    _delete(store, stored)
    first = _delta(store, token)
    after = _delta(store, first.token)

    assert (first.upserted, first.removed) == ((), ('a',))
    assert (after.upserted, after.removed) == ((), ())


def test_sync_reports_a_created_task_that_another_client_removed(store: InMemoryTaskStore):
    token = _load(store).token

    _ = _create(store, _task('a'))
    store.remove(CHORES.id, 'a')
    first = _delta(store, token)
    after = _delta(store, first.token)

    assert (first.upserted, first.removed) == ((), ('a',))
    assert (after.upserted, after.removed) == ((), ())


def test_sync_reports_nothing_for_a_task_created_and_deleted(store: InMemoryTaskStore):
    token = _load(store).token

    _delete(store, _create(store, _task('a')))
    delta = _delta(store, token)

    assert (delta.upserted, delta.removed) == ((), ())


def test_etags_from_writes_and_puts_never_collide(store: InMemoryTaskStore):
    put = store.put(_task('put'))
    created = _create(store, _task('created'))
    put_again = store.put(_task('put'))
    updated = _update(store, created)
    last = store.put(_task('last'))

    etags = [task.etag for task in (put, created, put_again, updated, last)]
    assert len(set(etags)) == len(etags)
