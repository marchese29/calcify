"""``TemplateCatalog``, apart from the streams that subscribe to it."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import replace

import pytest

from calcify.api import Context, TemplateCatalog
from calcify.db import NoSuchTemplate
from calcify.model.changes import TemplateAdded, TemplateChange, TemplateDeleted, TemplateUpdated
from calcify.model.ports import TemplateFeed
from calcify.model.templates import Template
from tests.support.api import SETTLE_SECONDS, a_template, hold
from tests.support.event_stream import until

BINS = a_template()
MARKER = a_template('marker')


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
        catalog = TemplateCatalog(attached.database)
        feed: TemplateFeed = catalog
        async with feed.subscribe() as subscription:
            await catalog.add(BINS)
            assert await catalog.change(BINS.id, lambda held: replace(held, summary=renamed.summary)) == renamed
            await catalog.remove(BINS.id)

            assert subscription.templates == (water,)
            assert await told_before_the_marker(catalog, subscription.changes) == [
                TemplateAdded(BINS),
                TemplateUpdated(before=BINS, after=renamed),
                TemplateDeleted(renamed),
            ]
        assert catalog.subscriber_count == 0

    asyncio.run(test())


def test_two_changes_to_one_template_at_once_both_survive(attached: Context, monkeypatch: pytest.MonkeyPatch):
    attached.database.add_template(BINS)

    def rename(held: Template) -> Template:
        return replace(held, summary='Bins')

    def raise_priority(held: Template) -> Template:
        return replace(held, priority=1)

    async def test():
        catalog = TemplateCatalog(attached.database)
        reached, release = hold(monkeypatch, attached.database, 'template')
        first = asyncio.create_task(catalog.change(BINS.id, rename))
        await until(reached.is_set)
        second = asyncio.create_task(catalog.change(BINS.id, raise_priority))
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
                            _ = await catalog.change(BINS.id, lambda held: replace(held, summary='Bins'))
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
                _ = await catalog.change(BINS.id, refuse)

            assert await told_before_the_marker(catalog, subscription.changes) == []

    asyncio.run(test())

    assert attached.database.templates() == (BINS, MARKER)


def test_an_unknown_template_can_be_neither_changed_nor_removed(attached: Context):
    attached.database.add_template(BINS)

    async def test():
        catalog = TemplateCatalog(attached.database)
        async with catalog.subscribe() as subscription:
            with pytest.raises(NoSuchTemplate):
                _ = await catalog.change('water', lambda held: held)
            with pytest.raises(NoSuchTemplate):
                await catalog.remove('water')

            assert await told_before_the_marker(catalog, subscription.changes) == []

    asyncio.run(test())

    assert attached.database.templates() == (BINS, MARKER)


def test_a_subscriber_too_far_behind_has_its_changes_ended(attached: Context):
    async def test():
        catalog = TemplateCatalog(attached.database, max_pending=2)
        async with catalog.subscribe() as subscription:
            for number in range(4):
                await catalog.add(a_template(str(number)))

            assert [change async for change in subscription.changes] == []

    asyncio.run(test())
