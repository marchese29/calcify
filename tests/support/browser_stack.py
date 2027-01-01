"""calcify for the browser tests: a real server that serves the built web client, with a CalDAV server and a test
identity provider of its own. It runs until interrupted (Ctrl-C).
"""

import os
import shutil
import tempfile
from pathlib import Path

import uvicorn

import calcify
from calcify.app import app
from calcify.frontend import serve_front_end
from tests.support.calcify_config import write_config
from tests.support.identity_provider import identity_provider_process
from tests.support.process import free_port
from tests.support.radicale import radicale_server

PORT = int(os.environ.get('CALCIFY_BROWSER_PORT', '8100'))
"""``web/playwright.config.ts`` reads the variable too."""

_BUILD = Path(__file__).parents[2] / 'web' / 'dist'


def main():
    with tempfile.TemporaryDirectory() as name:
        directory = Path(name)
        log = directory / 'provider.log'
        with radicale_server(directory) as radicale, identity_provider_process(free_port(), log) as provider:
            config = directory / 'calcify.toml'
            write_config(
                config,
                database=directory / 'calcify.db',
                public_url=f'http://127.0.0.1:{PORT}',
                caldav=radicale.add_account(),
                identity_provider=provider,
                poll_interval_seconds=1,
            )
            os.environ['CALCIFY_CONFIG'] = str(config)
            # The app's own folder does not hold the build yet. Laying it over keeps sign-in-failed.html; this goes
            # when the build is put in src/calcify/web.
            front_end = directory / 'front-end'
            _ = shutil.copytree(Path(calcify.__file__).parent / 'web', front_end)
            _ = shutil.copytree(_BUILD, front_end, dirs_exist_ok=True)
            serve_front_end(app, front_end)
            uvicorn.run(app, host='127.0.0.1', port=PORT)


if __name__ == '__main__':
    main()
