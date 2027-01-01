"""The reactor's definitions and checkpoint, read from and kept in the database."""

import asyncio
import threading
from collections.abc import Callable, Coroutine, Iterator
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from calcify.db import Database, Identity, StoredCheckpoint, StoredDefinitions
from calcify.db.schema import open_database
from calcify.model.ports import Checkpoint, Definitions
from calcify.model.tasks import Member
from calcify.model.templates import NoAssignee, NoDeadline, NoSchedule, Template

PLANTS = Template(
    id='plants',
    summary='Water plants',
    description=None,
    priority=0,
    categories=(),
    alarm=None,
    list_id='chores',
    schedule=NoSchedule(),
    due_rule=NoDeadline(),
    assignee=NoAssignee(),
    on_completed=(),
    apply_edits_to_open_instances=False,
)

AT = datetime(2026, 12, 30, 17, 45, 12, 345678, tzinfo=UTC)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / 'calcify.db'


@pytest.fixture
def database(path: Path) -> Iterator[Database]:
    with closing(Database(path)) as database:
        yield database


@pytest.fixture
def definitions(database: Database) -> Definitions:
    return StoredDefinitions(database)


@pytest.fixture
def checkpoint(database: Database) -> Checkpoint:
    return StoredCheckpoint(database)


def test_a_new_database_has_no_checkpoint(checkpoint: Checkpoint):
    assert asyncio.run(checkpoint.load()) is None


@pytest.mark.parametrize('zone', [UTC, timezone(timedelta(hours=-8))], ids=['utc', 'another-zone'])
def test_a_saved_checkpoint_loads_exactly_in_utc_after_reopening(path: Path, zone: timezone):
    with closing(Database(path)) as database:
        asyncio.run(StoredCheckpoint(database).save(AT.astimezone(zone)))

    with closing(Database(path)) as database:
        loaded = asyncio.run(StoredCheckpoint(database).load())

    assert loaded is not None
    assert (loaded, loaded.tzinfo) == (AT, UTC)


@pytest.mark.parametrize('step', [timedelta(days=1), timedelta(days=-1)], ids=['later', 'earlier'])
def test_a_second_save_replaces_the_first(checkpoint: Checkpoint, path: Path, step: timedelta):
    asyncio.run(checkpoint.save(AT))
    asyncio.run(checkpoint.save(AT + step))

    assert asyncio.run(checkpoint.load()) == AT + step
    with closing(open_database(path)) as connection:
        assert connection.execute('SELECT count(*) FROM checkpoint').fetchone() == (1,)


def test_a_template_is_read_as_it_is_stored_at_that_moment(database: Database, definitions: Definitions):
    assert asyncio.run(definitions.template('plants')) is None

    database.add_template(PLANTS)
    assert asyncio.run(definitions.template('plants')) == PLANTS

    renamed = replace(PLANTS, summary='Feed plants')
    database.replace_template(renamed)
    assert asyncio.run(definitions.template('plants')) == renamed


def test_a_removed_member_is_left_out(database: Database, definitions: Definitions):
    _ = database.sign_in(Identity('one', 'Dan'))
    _ = database.sign_in(Identity('two', 'Sam'))

    _ = database.remove_member('dan')

    assert asyncio.run(definitions.members()) == (Member('sam', 'Sam'),)


def _held_up[**P, R](call: Callable[P, R], released: threading.Event) -> Callable[P, R]:
    def wait_and_call(*args: P.args, **kwargs: P.kwargs) -> R:
        assert released.wait(timeout=5), 'the event loop was blocked'
        return call(*args, **kwargs)

    return wait_and_call


type PortCall = Callable[[Database], Coroutine[None, None, object]]

PORT_CALLS: dict[str, PortCall] = {
    'template': lambda database: StoredDefinitions(database).template('plants'),
    'members': lambda database: StoredDefinitions(database).members(),
    'load': lambda database: StoredCheckpoint(database).load(),
    'save': lambda database: StoredCheckpoint(database).save(AT),
}


@pytest.mark.parametrize('call', PORT_CALLS.values(), ids=PORT_CALLS.keys())
def test_a_held_up_database_call_leaves_the_event_loop_running(
    database: Database, monkeypatch: pytest.MonkeyPatch, call: PortCall
):
    released = threading.Event()
    monkeypatch.setattr(database, 'template', _held_up(database.template, released))
    monkeypatch.setattr(database, 'members', _held_up(database.members, released))
    monkeypatch.setattr(database, 'load_checkpoint', _held_up(database.load_checkpoint, released))
    monkeypatch.setattr(database, 'save_checkpoint', _held_up(database.save_checkpoint, released))

    async def run():
        # Runs only once the loop is free, and the database call waits for it.
        _ = asyncio.get_running_loop().call_soon(released.set)
        _ = await call(database)

    asyncio.run(run())
