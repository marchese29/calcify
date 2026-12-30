"""``Changes``, apart from what puts changes in it."""

import asyncio

import pytest

from calcify.subscriber import Changes


@pytest.mark.parametrize(
    ('limit', 'put'), [(0, ['one']), (2, ['one', 'two', 'three'])], ids=['none may wait', 'two may wait']
)
def test_a_reader_with_more_waiting_than_the_limit_is_ended(limit: int, put: list[str]):
    async def run():
        changes = Changes[str](limit)
        for change in put:
            changes.put(change)

        assert [change async for change in changes] == []

    asyncio.run(run())


def test_a_reader_with_as_many_waiting_as_the_limit_reads_them_all():
    async def run():
        changes = Changes[str](2)
        changes.put('one')
        changes.put('two')

        assert [await anext(changes), await anext(changes)] == ['one', 'two']

    asyncio.run(run())
