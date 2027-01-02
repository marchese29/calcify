"""calcify for the browser tests: a real server that serves the built web client, with a CalDAV server and a test
identity provider of its own, the sample household loaded and today pinned. It runs until interrupted (Ctrl-C).
"""

import json
import os
import tempfile
from datetime import date
from pathlib import Path

import uvicorn

from calcify.app import app
from tests.support.caldav_client import dav_client, make_calendar
from tests.support.calcify_config import write_config
from tests.support.household import DAN, LIST_ID, TEELA, load_household
from tests.support.identity_provider import identity_provider_process
from tests.support.process import free_port
from tests.support.radicale import radicale_server

PORT = int(os.environ.get('CALCIFY_BROWSER_PORT', '8100'))
"""``web/playwright.config.ts`` reads the variable too."""

HOST = os.environ.get('CALCIFY_BROWSER_HOST', '127.0.0.1')
"""The address calcify and the identity provider listen on and are reached at.

Set it to this machine's address on the network to open the app from another device.
"""

PUBLIC_URL = os.environ.get('CALCIFY_BROWSER_PUBLIC_URL', f'http://{HOST}:{PORT}')
"""Where the browser reaches calcify, which is the dev server's address when signing in through that."""

_WEB = Path(__file__).parents[2] / 'web'

TODAY = date.fromisoformat(
    os.environ.get('CALCIFY_BROWSER_TODAY') or json.loads((_WEB / 'browser-tests' / 'today.json').read_text())['today']
)
"""The pinned day. The browser tests read the file too, to pin the browser's clock.

A browser whose clock is not pinned, such as a phone's, counts days from its own today, so set the variable
to the real day when opening the app from one.
"""


def main():
    with tempfile.TemporaryDirectory() as name:
        directory = Path(name)
        log = directory / 'provider.log'
        with (
            radicale_server(directory) as radicale,
            identity_provider_process(free_port(), log, people=(DAN, TEELA), host=HOST) as provider,
        ):
            account = radicale.add_account()
            with dav_client(account) as dav:
                _ = make_calendar(dav, LIST_ID, name='House')
            config = directory / 'calcify.toml'
            write_config(
                config,
                database=directory / 'calcify.db',
                public_url=PUBLIC_URL,
                caldav=account,
                identity_provider=provider,
                poll_interval_seconds=1,
                admin=DAN.sub,
                today=TODAY,
            )
            os.environ['CALCIFY_CONFIG'] = str(config)
            # Before the port opens, so that whoever waits for it finds the household there.
            load_household(config)
            uvicorn.run(app, host=HOST, port=PORT)


if __name__ == '__main__':
    main()
