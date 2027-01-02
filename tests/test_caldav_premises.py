"""What the phase tests need the CalDAV server to do. Section 2 of the plans for phases 2 to 5 in docs/plans/."""

from collections.abc import Callable, Iterator
from urllib.parse import urljoin, urlsplit

import httpx2
import pytest

from tests.support.caldav import CalDavAccount, CalDavServerError
from tests.support.caldav_client import (
    calendar_home,
    calendars,
    complete_object,
    dav_client,
    delete_calendar,
    etag,
    lines_by_uid,
    make_calendar,
    object_lines,
    objects_by_uid,
    put_object,
    rename_calendar,
    rewrite_todo,
    share_calendar,
    sync,
    todo_properties,
    vtodo,
)
from tests.support.jmap import state_changes


@pytest.fixture
def client(caldav_server: CalDavAccount) -> Iterator[httpx2.Client]:
    with dav_client(caldav_server) as client:
        yield client


def test_unmodeled_properties_are_read_back(client: httpx2.Client) -> None:
    url = urljoin(make_calendar(client, 'home'), 'seeded.ics')
    # Long enough that the server has to fold it.
    location = 'LOCATION:The shelf in the hall cupboard\\, behind the spare light bulbs and the box of old keys'
    put_object(client, url, vtodo('seeded', 'SUMMARY:Water plants', 'X-APPLE-SORT-ORDER:734000000', location))

    lines = object_lines(client, url)

    assert 'X-APPLE-SORT-ORDER:734000000' in lines
    assert location in lines


def test_a_direct_completion_keeps_the_calcify_properties_and_the_alarm(client: httpx2.Client) -> None:
    url = urljoin(make_calendar(client, 'home'), 'chore.ics')
    kept = ['X-CALCIFY-TEMPLATE:empty-dishwasher', 'X-CALCIFY-PREV:started', 'X-CALCIFY-ASSIGNEE:dana']
    alarm = ['BEGIN:VALARM', 'ACTION:DISPLAY', 'DESCRIPTION:Reminder', 'TRIGGER;RELATED=END:PT0S', 'END:VALARM']
    put_object(client, url, vtodo('chore', 'DUE:20270105T170000Z', *kept, *alarm))

    complete_object(client, url)

    lines = object_lines(client, url)
    assert {'STATUS:COMPLETED', *kept, *alarm} <= set(lines), lines
    assert 'COMPLETED' in todo_properties(lines), lines


def test_task_states_one_time_marks_and_task_times_are_read_back(client: httpx2.Client) -> None:
    url = urljoin(make_calendar(client, 'home'), 'chore.ics')
    kept = [
        'X-CALCIFY-STATE:blocked',
        'X-CALCIFY-ONE-TIME:yes',
        'COMMENT:Waiting for a part\\, due Friday',
        'CREATED:20260102T030405Z',
        'LAST-MODIFIED:20260203T040506Z',
    ]
    put_object(client, url, vtodo('chore', *kept))

    lines = object_lines(client, url)
    assert set(kept) <= set(lines), lines

    complete_object(client, url)

    lines = object_lines(client, url)
    assert {'STATUS:COMPLETED', *kept} <= set(lines), lines


def test_a_rewrite_changes_only_the_tasks_own_properties(client: httpx2.Client) -> None:
    calendar = make_calendar(client, 'home')
    url = urljoin(calendar, 'task.ics')
    alarm = ['BEGIN:VALARM', 'ACTION:DISPLAY', 'DESCRIPTION:Reminder', 'TRIGGER;RELATED=END:PT0S', 'END:VALARM']
    put_object(client, url, vtodo('task', 'DESCRIPTION:Before', 'DUE:20270105T170000Z', *alarm))

    rewrite_todo(client, url, {'DESCRIPTION': None, 'SUMMARY': 'After'})

    lines = lines_by_uid(client, calendar)['task']
    properties = todo_properties(lines)
    assert properties['SUMMARY'] == 'After'
    assert properties['DUE'] == '20270105T170000Z'
    assert 'DESCRIPTION' not in properties
    assert set(alarm) <= set(lines), lines


def test_etag_after_a_direct_write_is_stable_and_is_the_one_a_sync_gives(client: httpx2.Client) -> None:
    calendar = make_calendar(client, 'home')
    url = urljoin(calendar, 'task.ics')
    put_object(client, url, vtodo('task', 'SUMMARY:Before'))
    before = etag(client, url)
    _, token = sync(client, calendar, token='')

    put_object(client, url, vtodo('task', 'SUMMARY:After'))
    after = etag(client, url)
    changed, _ = sync(client, calendar, token)

    assert etag(client, url) == after
    assert changed == {urlsplit(url).path: after}
    assert after != before


def test_task_list_made_later_is_found_from_the_calendar_home(client: httpx2.Client) -> None:
    first = make_calendar(client, 'home')
    put_object(client, urljoin(first, 'task.ics'), vtodo('task'))

    second = make_calendar(client, 'errands')

    assert calendars(client)[urlsplit(second).path].components == ['VTODO']


def test_objects_are_listed_by_uid_whatever_their_file_names(client: httpx2.Client) -> None:
    calendar = make_calendar(client, 'home')
    first, second = urljoin(calendar, 'first-file.ics'), urljoin(calendar, 'second-file.ics')
    # Apple's clients give an alarm a UID of its own.
    alarm = ['BEGIN:VALARM', 'UID:alarm-uid', 'ACTION:DISPLAY', 'DESCRIPTION:Due', 'TRIGGER:-PT5M', 'END:VALARM']
    put_object(client, first, vtodo('first-uid', 'DUE:20270105T090000Z', *alarm))
    put_object(client, second, vtodo('second-uid'))

    assert objects_by_uid(client, calendar) == {'first-uid': first, 'second-uid': second}


def test_empty_calendar_lists_no_objects(client: httpx2.Client) -> None:
    assert objects_by_uid(client, make_calendar(client, 'home')) == {}


def test_renamed_calendar_is_read_back_at_the_same_url(client: httpx2.Client) -> None:
    calendar = make_calendar(client, 'home', name='Home')

    rename_calendar(client, calendar, 'House')

    assert calendars(client)[urlsplit(calendar).path].name == 'House'


def test_deleted_calendar_is_gone_from_the_calendar_home(client: httpx2.Client) -> None:
    kept = make_calendar(client, 'home')
    deleted = make_calendar(client, 'errands')
    put_object(client, urljoin(deleted, 'task.ics'), vtodo('task'))

    delete_calendar(client, deleted)

    assert list(calendars(client)) == [urlsplit(kept).path]


@pytest.mark.usefixtures('stalwart_only')
@pytest.mark.parametrize('by_the_owner', [True, False], ids=['by the owner', 'by an account it is shared with'])
def test_a_direct_write_is_announced_on_the_owners_event_stream(
    client: httpx2.Client,
    caldav_server: CalDavAccount,
    new_caldav_account: Callable[[], CalDavAccount],
    by_the_owner: bool,
) -> None:
    calendar = make_calendar(client, 'home')
    with dav_client(new_caldav_account()) as other:
        share_calendar(client, calendar, other)
        with state_changes(caldav_server, 'CalendarEvent') as changes:
            put_object(client if by_the_owner else other, urljoin(calendar, 'task.ics'), vtodo('task'))

            assert 'CalendarEvent' in next(changes)


@pytest.mark.usefixtures('stalwart_only')
def test_a_new_task_list_is_announced_on_the_owners_event_stream(
    client: httpx2.Client, caldav_server: CalDavAccount
) -> None:
    with state_changes(caldav_server, 'Calendar') as changes:
        _ = make_calendar(client, 'home')

        assert 'Calendar' in next(changes)


def _rename(client: httpx2.Client, url: str) -> None:
    rename_calendar(client, url, 'House')


@pytest.mark.parametrize('helper', [object_lines, objects_by_uid, lines_by_uid, _rename, delete_calendar])
def test_helper_raises_for_a_url_the_server_refuses(
    client: httpx2.Client, helper: Callable[[httpx2.Client, str], object]
) -> None:
    missing = urljoin(calendar_home(client), 'no-such-calendar/')

    with pytest.raises(CalDavServerError):
        _ = helper(client, missing)


def test_an_object_deleted_during_the_query_is_left_out() -> None:
    # Stalwart's answer when a delete lands in the middle of the query, which no test can time.
    body = """<d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">
        <d:response><d:href>/home/gone.ics</d:href><d:status>HTTP/1.1 404 Not Found</d:status></d:response>
        <d:response><d:href>/home/kept.ics</d:href><d:propstat>
            <d:prop><c:calendar-data>BEGIN:VCALENDAR
BEGIN:VTODO
UID:kept
END:VTODO
END:VCALENDAR</c:calendar-data></d:prop><d:status>HTTP/1.1 200 OK</d:status>
        </d:propstat></d:response>
    </d:multistatus>"""
    transport = httpx2.MockTransport(lambda _: httpx2.Response(207, text=body))

    with httpx2.Client(transport=transport) as client:
        assert lines_by_uid(client, 'http://caldav.test/home/').keys() == {'kept'}


def test_rename_raises_when_only_the_property_is_refused() -> None:
    # No real server refuses a display name on request, so this answer is made up.
    body = """<d:multistatus xmlns:d="DAV:"><d:response><d:href>/home/</d:href><d:propstat>
        <d:prop><d:displayname/></d:prop><d:status>HTTP/1.1 403 Forbidden</d:status>
    </d:propstat></d:response></d:multistatus>"""
    transport = httpx2.MockTransport(lambda _: httpx2.Response(207, text=body))

    with httpx2.Client(transport=transport) as client, pytest.raises(CalDavServerError):
        rename_calendar(client, 'http://caldav.test/home/', 'House')
