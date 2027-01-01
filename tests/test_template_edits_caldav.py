"""What an edit of a template writes to an open instance on a real CalDAV server, through the API and a reactor."""

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import replace

import httpx2
import pytest

from calcify.api import Context
from calcify.model.templates import DueRule, NoDeadline, SameDay
from calcify.store import open_store
from tests.support.account import TIMEZONE, account_config, put_task
from tests.support.api import a_template, serving_tasks
from tests.support.caldav import CalDavAccount
from tests.support.caldav_client import make_calendar, object_lines
from tests.support.reactor import reacting

LIMIT = 60
"""Seconds for a whole test. Generous, so that a slow server can't fail it."""


def _alarm(trigger: str) -> tuple[str, ...]:
    return ('BEGIN:VALARM', 'ACTION:DISPLAY', 'DESCRIPTION:Due', f'TRIGGER;RELATED=END:{trigger}', 'END:VALARM')


THEIRS = (
    'SUMMARY:Theirs',
    'DESCRIPTION:Their notes',
    'PRIORITY:9',
    'CATEGORIES:theirs',
    'DUE:20270119T090000Z',
    'X-CALCIFY-ASSIGNEE:someone',
    'X-CALCIFY-TEMPLATE:bins',
    'X-OTHER:kept',
    *_alarm('-PT5M'),
)
"""An open instance of ``bins``, as another client left it."""

STAMPS = ('DTSTAMP', 'LAST-MODIFIED', 'SEQUENCE')
"""What any write moves on."""


@pytest.fixture
def context(attached: Context) -> Context:
    bins = replace(a_template(), due_rule=SameDay(), apply_edits_to_open_instances=True)
    attached.database.add_template(bins)
    return attached


@pytest.fixture
def chores(dav: httpx2.Client) -> str:
    return make_calendar(dav, 'chores')


@asynccontextmanager
async def _serving(
    context: Context, account: CalDavAccount
) -> AsyncGenerator[tuple[httpx2.AsyncClient, Callable[[], Awaitable[None]]]]:
    async with asyncio.timeout(LIMIT), open_store(account_config(account), TIMEZONE) as store:
        async with serving_tasks(context, store) as (calcify, state), reacting(context, state) as settled:
            yield calcify, settled


def _content(lines: list[str]) -> list[str]:
    """The lines in an order that does not depend on the writer's, without those any write moves on."""
    return sorted(line for line in lines if not line.startswith(STAMPS))


@pytest.mark.parametrize(
    ('body', 'gone', 'arrived'),
    [
        pytest.param({'summary': 'New'}, ('SUMMARY:Theirs',), ('SUMMARY:New',), id='title'),
        pytest.param(
            {'description': 'New notes'}, ('DESCRIPTION:Their notes',), ('DESCRIPTION:New notes',), id='notes'
        ),
        pytest.param({'priority': 1}, ('PRIORITY:9',), ('PRIORITY:1',), id='priority'),
        pytest.param({'categories': ['new']}, ('CATEGORIES:theirs',), ('CATEGORIES:new',), id='tags'),
        pytest.param(
            {'alarm': {'before_due': 'PT15M'}},
            ('TRIGGER;RELATED=END:-PT5M',),
            ('TRIGGER;RELATED=END:-PT15M',),
            id='alarm',
        ),
        pytest.param(
            # the member that the client is signed in as
            {'assignee': {'kind': 'fixed', 'member': 'dan'}},
            ('X-CALCIFY-ASSIGNEE:someone',),
            ('X-CALCIFY-ASSIGNEE:dan',),
            id='assignee rule',
        ),
    ],
)
def test_an_edit_of_one_field_leaves_all_else_as_another_client_wrote_it(
    context: Context,
    caldav_server: CalDavAccount,
    dav: httpx2.Client,
    chores: str,
    body: dict[str, object],
    gone: tuple[str, ...],
    arrived: tuple[str, ...],
):
    url = f'{chores}bin.ics'
    # with a due date, or an alarm edit would see no change to make to calcify's copy
    put_task(dav, url, 'bin', 'DUE:20270112T090000Z', 'X-CALCIFY-TEMPLATE:bins')

    async def run():
        async with _serving(context, caldav_server) as (calcify, settled):
            # after calcify's copy was loaded, so that it has not seen this
            put_task(dav, url, 'bin', *THEIRS)
            written = object_lines(dav, url)

            response = await calcify.patch('/api/templates/bins', json=body)
            assert response.status_code == 200, response.text
            await settled()

            expected = [line for line in written if line not in gone]
            assert _content(object_lines(dav, url)) == _content([*expected, *arrived])

    asyncio.run(run())


DUE_ON_THE_10TH = 'DUE;VALUE=DATE:20350110'
UNDUE = tuple(line for line in THEIRS if not line.startswith('DUE'))
"""``THEIRS`` without its due date."""


@pytest.mark.parametrize(
    ('due_rule', 'body', 'held', 'gone', 'arrived'),
    [
        pytest.param(
            SameDay(),
            {'due_rule': {'kind': 'window', 'length': 'P7D'}},
            (DUE_ON_THE_10TH,),
            (DUE_ON_THE_10TH,),
            ('DUE;VALUE=DATE:20350117',),
            id='moves with the rule',
        ),
        pytest.param(
            SameDay(),
            {'schedule': {'kind': 'calendar', 'pattern': 'FREQ=MONTHLY;BYMONTHDAY=20', 'starts': '2035-01-01'}},
            (DUE_ON_THE_10TH,),
            (DUE_ON_THE_10TH,),
            ('DUE;VALUE=DATE:20350120',),
            id='moves with the schedule',
        ),
        pytest.param(
            NoDeadline(),
            {'due_rule': {'kind': 'same_day'}},
            (),
            (),
            # with no schedule, the day the instance was made
            ('DUE;VALUE=DATE:20200102',),
            id='appears',
        ),
        pytest.param(
            SameDay(),
            {'due_rule': {'kind': 'no_deadline'}},
            (DUE_ON_THE_10TH,),
            (DUE_ON_THE_10TH, *_alarm('-PT5M')),
            (),
            id='goes',
        ),
    ],
)
def test_an_edit_that_changes_the_due_date_leaves_all_else_as_another_client_wrote_it(
    context: Context,
    caldav_server: CalDavAccount,
    dav: httpx2.Client,
    chores: str,
    due_rule: DueRule,
    body: dict[str, object],
    held: tuple[str, ...],
    gone: tuple[str, ...],
    arrived: tuple[str, ...],
):
    context.database.replace_template(replace(a_template(), due_rule=due_rule, apply_edits_to_open_instances=True))
    url = f'{chores}bin.ics'
    # an alarm is relative to a due date, so an instance without one has none
    theirs = UNDUE if held else tuple(line for line in UNDUE if line not in _alarm('-PT5M'))
    put_task(dav, url, 'bin', 'CREATED:20200102T200000Z', *theirs, *held)

    async def run():
        async with _serving(context, caldav_server) as (calcify, settled):
            written = object_lines(dav, url)

            response = await calcify.patch('/api/templates/bins', json=body)
            assert response.status_code == 200, response.text
            await settled()

            expected = [line for line in written if line not in gone]
            assert _content(object_lines(dav, url)) == _content([*expected, *arrived])

    asyncio.run(run())
