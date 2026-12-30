"""``Membership``, apart from the streams that subscribe to it."""

import asyncio

from calcify.api import Context, Membership
from tests.support.api import sign_in


def test_a_subscriber_too_far_behind_has_its_changes_ended(attached: Context):
    _ = sign_in(attached)

    async def test():
        membership = Membership(attached.database, max_pending=2)
        async with membership.subscribe('dan') as subscription:
            for name in ('one', 'two', 'three', 'four'):
                _ = await membership.rename('dan', name)

            assert [change async for change in subscription.changes] == []

    asyncio.run(test())
