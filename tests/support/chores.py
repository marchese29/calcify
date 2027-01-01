"""The dishwasher example: completing "Start" creates the next "Start", and "Empty" for a member."""

import re
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import httpx2

from calcify.db import Database, Identity
from calcify.model.duration import CalendarDuration
from calcify.model.tasks import Alarm
from calcify.model.templates import CreateAction, FixedAssignee, OffsetDue, ScheduleDue
from tests.support.account import put_task
from tests.support.api import a_template
from tests.support.caldav_client import etag, lines_by_uid, make_calendar, objects_by_uid, todo_properties
from tests.support.calcify_process import Settings


@dataclass(frozen=True)
class Chores:
    """The lists, templates and member of the dishwasher example, and "Start" as the open instance ``first``."""

    start_list: str
    empty_list: str
    member: str
    first: str
    """The URL of the instance."""


def add_chores(settings: Settings, dav: httpx2.Client, empty_due: str = 'PT4H') -> Chores:
    start_list, empty_list = make_calendar(dav, 'chores'), make_calendar(dav, 'kitchen')
    with closing(Database(settings.database)) as database:
        member = database.sign_in(Identity('sub-1', 'Dan')).member.id
        empty = replace(
            a_template('empty', 'Empty'),
            list_id='kitchen',
            alarm=Alarm(CalendarDuration.parse('PT0S')),
            assignee=FixedAssignee(member),
        )
        start = replace(
            a_template('start', 'Start'),
            on_completed=(
                CreateAction('start', ScheduleDue(), None),
                CreateAction('empty', OffsetDue(CalendarDuration.parse(empty_due)), None),
            ),
        )
        database.add_template(start)
        database.add_template(empty)
    first = f'{start_list}first.ics'
    put_task(dav, first, 'first', 'X-CALCIFY-TEMPLATE:start')
    return Chores(start_list, empty_list, member, first)


def follow_ups(dav: httpx2.Client, calendar: str) -> list[list[str]]:
    """The lines of each task in the list that follows ``first``."""
    return [lines for lines in lines_by_uid(dav, calendar).values() if 'X-CALCIFY-PREV:first' in lines]


def followed_up(dav: httpx2.Client, chores: Chores) -> bool:
    """Whether both follow-ups of ``first`` are on the server."""
    return bool(follow_ups(dav, chores.start_list) and follow_ups(dav, chores.empty_list))


def the_follow_ups(dav: httpx2.Client, chores: Chores) -> tuple[list[str], list[str]]:
    """The one follow-up of each template, both open."""
    [start] = follow_ups(dav, chores.start_list)
    [empty] = follow_ups(dav, chores.empty_list)
    assert 'STATUS:COMPLETED' not in start + empty
    return start, empty


def follow_up_etags(dav: httpx2.Client, chores: Chores) -> dict[str, str]:
    """The ETag of each follow-up of ``first``, in both lists, by UID."""
    etags: dict[str, str] = {}
    for calendar in (chores.start_list, chores.empty_list):
        urls = objects_by_uid(dav, calendar)
        for lines in follow_ups(dav, calendar):
            uid = todo_properties(lines)['UID']
            etags[uid] = etag(dav, urls[uid])
    return etags


def moment(lines: list[str], name: str) -> datetime:
    """The time in the property, which is in UTC or names its zone."""
    [line] = [line for line in lines if re.match(f'{name}[;:]', line)]
    head, _, value = line.partition(':')
    zone = ZoneInfo(head.partition('TZID=')[2]) if 'TZID=' in head else UTC
    return datetime.strptime(value.removesuffix('Z'), '%Y%m%dT%H%M%S').replace(tzinfo=zone)
