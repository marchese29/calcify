from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from calcify.model.config import CalDavConfig, Config, OidcConfig
from calcify.model.tasks import Task, TaskStatus


@pytest.mark.parametrize(
    ('status', 'is_open'),
    [(TaskStatus.NEEDS_ACTION, True), (TaskStatus.COMPLETED, False), (TaskStatus.CANCELLED, False)],
)
def test_task_is_open_only_while_it_needs_action(status: TaskStatus, is_open: bool):
    task = Task(list_id='home', uid='abc-123', etag='"etag-1"', summary='Take out the bins', status=status)

    assert task.is_open is is_open


def test_config_defaults_and_keeps_secrets_out_of_repr():
    caldav = CalDavConfig(url='https://dav.example/', username='household', password='caldav-secret')
    oidc = OidcConfig(issuer='https://id.example', client_id='calcify', client_secret='oidc-secret')
    config = Config(
        database=Path('calcify.db'),
        public_url='https://calcify.example',
        timezone=ZoneInfo('America/Los_Angeles'),
        caldav=caldav,
        oidc=oidc,
    )

    for shown in (repr(config), repr(caldav), repr(oidc)):
        assert 'caldav-secret' not in shown
        assert 'oidc-secret' not in shown
    assert caldav.exclude_lists == ()
    assert caldav.poll_interval_seconds == 45
