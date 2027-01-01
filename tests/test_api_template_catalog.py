"""``TemplateCatalog``, apart from the streams that subscribe to it."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, date, datetime, time
from typing import Any

import pytest

from calcify.api import Context, TemplateCatalog
from calcify.db import NoSuchTemplate
from calcify.model.changes import TemplateAdded, TemplateChange, TemplateDeleted, TemplateStarted, TemplateUpdated
from calcify.model.ports import FirstDates, TemplateFeed
from calcify.model.templates import CalendarSchedule, Template, WeekendRule
from tests.support.api import SETTLE_SECONDS, a_template, hold
from tests.support.event_stream import until

BINS = a_template()
MARKER = a_template('marker')
EDITED = datetime(2027, 1, 6, 12, tzinfo=UTC)


async def told_before_the_marker(
    catalog: TemplateCatalog, changes: AsyncIterator[TemplateChange]
) -> list[TemplateChange]:
    """Adds ``MARKER``, and gives the changes that arrive before that one."""
    await catalog.add(MARKER)
    told: list[TemplateChange] = []
    while (change := await anext(changes)) != TemplateAdded(MARKER):
        told.append(change)
    return told


def test_a_subscriber_gets_the_templates_and_each_change_after_them(attached: Context):
    water = a_template('water', 'Water the plants')
    renamed = replace(BINS, summary='Bins')
    attached.database.add_template(water)

    async def test():
        catalog = TemplateCatalog(attached.database, now=lambda: EDITED)
        feed: TemplateFeed = catalog
        async with feed.subscribe() as subscription:
            await catalog.add(BINS)
            for change_open_instances in (True, False):
                changed = await catalog.change(
                    BINS.id,
                    lambda held: replace(held, summary=renamed.summary),
                    change_open_instances=change_open_instances,
                )
                assert changed == renamed
            await catalog.remove(BINS.id)

            assert subscription.templates == (water,)
            assert await told_before_the_marker(catalog, subscription.changes) == [
                TemplateAdded(BINS),
                TemplateUpdated(before=BINS, after=renamed, at=EDITED, change_open_instances=True),
                TemplateUpdated(before=renamed, after=renamed, at=EDITED, change_open_instances=False),
                TemplateDeleted(renamed),
            ]
        assert catalog.subscriber_count == 0

    asyncio.run(test())


def test_an_edit_is_timed_before_it_is_stored(attached: Context):
    attached.database.add_template(BINS)
    stored_when_timed: list[Template | None] = []

    def now() -> datetime:
        stored_when_timed.append(attached.database.template(BINS.id))
        return EDITED

    async def test():
        catalog = TemplateCatalog(attached.database, now=now)
        _ = await catalog.change(BINS.id, lambda held: replace(held, summary='Bins'), change_open_instances=True)

    asyncio.run(test())

    assert stored_when_timed == [BINS]


def test_two_changes_to_one_template_at_once_both_survive(attached: Context, monkeypatch: pytest.MonkeyPatch):
    attached.database.add_template(BINS)

    def rename(held: Template) -> Template:
        return replace(held, summary='Bins')

    def raise_priority(held: Template) -> Template:
        return replace(held, priority=1)

    async def test():
        catalog = TemplateCatalog(attached.database)
        reached, release = hold(monkeypatch, attached.database, 'template')
        first = asyncio.create_task(catalog.change(BINS.id, rename, change_open_instances=True))
        await until(reached.is_set)
        second = asyncio.create_task(catalog.change(BINS.id, raise_priority, change_open_instances=True))
        _ = await asyncio.wait((second,), timeout=SETTLE_SECONDS)
        release.set()
        _ = await asyncio.gather(first, second)

    asyncio.run(test())

    assert attached.database.templates() == (replace(BINS, summary='Bins', priority=1),)


@pytest.mark.parametrize('method', ['add_template', 'replace_template', 'remove_template'])
def test_a_change_that_fails_in_the_database_is_not_told(
    attached: Context, monkeypatch: pytest.MonkeyPatch, method: str
):
    attached.database.add_template(BINS)

    def fail(_argument: object) -> None:
        raise OSError('the disk is gone')

    async def test():
        catalog = TemplateCatalog(attached.database)
        async with catalog.subscribe() as subscription:
            with monkeypatch.context() as broken:
                broken.setattr(attached.database, method, fail)
                with pytest.raises(OSError):
                    match method:
                        case 'add_template':
                            await catalog.add(a_template('water'))
                        case 'replace_template':
                            _ = await catalog.change(
                                BINS.id, lambda held: replace(held, summary='Bins'), change_open_instances=True
                            )
                        case _:
                            await catalog.remove(BINS.id)

            assert await told_before_the_marker(catalog, subscription.changes) == []

    asyncio.run(test())

    assert attached.database.templates() == (BINS, MARKER)


def test_a_function_that_raises_changes_nothing(attached: Context):
    attached.database.add_template(BINS)

    def refuse(_held: Template) -> Template:
        raise ValueError('not that')

    async def test():
        catalog = TemplateCatalog(attached.database)
        async with catalog.subscribe() as subscription:
            with pytest.raises(ValueError, match='not that'):
                _ = await catalog.change(BINS.id, refuse, change_open_instances=True)

            assert await told_before_the_marker(catalog, subscription.changes) == []

    asyncio.run(test())

    assert attached.database.templates() == (BINS, MARKER)


def test_an_unknown_template_can_be_neither_changed_nor_removed(attached: Context):
    attached.database.add_template(BINS)

    async def test():
        catalog = TemplateCatalog(attached.database)
        async with catalog.subscribe() as subscription:
            with pytest.raises(NoSuchTemplate):
                _ = await catalog.change('water', lambda held: held, change_open_instances=True)
            with pytest.raises(NoSuchTemplate):
                await catalog.remove('water')

            assert await told_before_the_marker(catalog, subscription.changes) == []

    asyncio.run(test())

    assert attached.database.templates() == (BINS, MARKER)


def weekly(starts: date | None, pattern: str = 'FREQ=WEEKLY', **fields: Any) -> Template:
    return replace(BINS, schedule=CalendarSchedule(pattern, starts, **fields))


UNDATED = weekly(None)
FIRST = date(2035, 1, 6)
SECOND = date(2035, 1, 13)


def test_a_first_date_is_stored_and_told_to_every_subscriber_once(attached: Context):
    attached.database.add_template(UNDATED)

    async def test():
        catalog = TemplateCatalog(attached.database)
        first_dates: FirstDates = catalog
        async with catalog.subscribe() as one, catalog.subscribe() as other:
            assert await first_dates.set_first_date(UNDATED, FIRST) == weekly(FIRST)

            # the marker is added once, and both are told of it
            await catalog.add(MARKER)
            for subscription in (one, other):
                told = [await anext(subscription.changes), await anext(subscription.changes)]
                assert told == [TemplateStarted(weekly(FIRST)), TemplateAdded(MARKER)]

    asyncio.run(test())

    assert attached.database.template(BINS.id) == weekly(FIRST)


@pytest.mark.parametrize(
    'held',
    [
        pytest.param(weekly(SECOND), id='dated already'),
        pytest.param(weekly(None, 'FREQ=DAILY'), id='another pattern'),
        pytest.param(weekly(None, weekend=WeekendRule.AFTER), id='another weekend rule'),
        pytest.param(weekly(None, time=time(9)), id='another time'),
        pytest.param(None, id='deleted'),
    ],
)
def test_a_template_that_has_changed_gets_no_first_date(attached: Context, held: Template | None):
    if held is not None:
        attached.database.add_template(held)

    async def test():
        catalog = TemplateCatalog(attached.database)
        async with catalog.subscribe() as subscription:
            assert await catalog.set_first_date(UNDATED, FIRST) == held

            assert await told_before_the_marker(catalog, subscription.changes) == []

    asyncio.run(test())

    assert attached.database.template(BINS.id) == held


def test_of_two_first_dates_at_once_one_is_stored(attached: Context, monkeypatch: pytest.MonkeyPatch):
    attached.database.add_template(UNDATED)

    async def test():
        catalog = TemplateCatalog(attached.database)
        reached, release = hold(monkeypatch, attached.database, 'template')
        first = asyncio.create_task(catalog.set_first_date(UNDATED, FIRST))
        await until(reached.is_set)
        second = asyncio.create_task(catalog.set_first_date(UNDATED, SECOND))
        _ = await asyncio.wait((second,), timeout=SETTLE_SECONDS)
        release.set()

        assert await asyncio.gather(first, second) == [weekly(FIRST), weekly(FIRST)]

    asyncio.run(test())


def test_a_first_date_the_database_fails_is_not_told(attached: Context, monkeypatch: pytest.MonkeyPatch):
    attached.database.add_template(UNDATED)

    def fail(_template: Template) -> None:
        raise OSError('the disk is gone')

    async def test():
        catalog = TemplateCatalog(attached.database)
        async with catalog.subscribe() as subscription:
            with monkeypatch.context() as broken:
                broken.setattr(attached.database, 'replace_template', fail)
                with pytest.raises(OSError):
                    _ = await catalog.set_first_date(UNDATED, FIRST)

            assert await told_before_the_marker(catalog, subscription.changes) == []

    asyncio.run(test())

    assert attached.database.template(BINS.id) == UNDATED


def test_a_subscriber_too_far_behind_has_its_changes_ended(attached: Context):
    async def test():
        catalog = TemplateCatalog(attached.database, max_pending=2)
        async with catalog.subscribe() as subscription:
            for number in range(4):
                await catalog.add(a_template(str(number)))

            assert [change async for change in subscription.changes] == []

    asyncio.run(test())
