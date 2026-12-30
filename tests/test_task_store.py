"""The in-memory `TaskStore` that other tests build against."""

import asyncio
from collections.abc import Callable

import pytest

from calcify.model.ports import DeltaSync, FullSync, StoreError, SyncToken, TaskStore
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
