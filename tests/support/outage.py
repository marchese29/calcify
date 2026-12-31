"""An outage of the CalDAV server, as calcify sees it: every request of its own dropped without an answer."""

import threading
from collections.abc import Callable
from datetime import datetime

from tests.support.calcify_process import Settings, checkpoint
from tests.support.stand_in import DROPPED, Proxy, Reply, Request


class Outage:
    """The ``intercept`` of a ``Proxy``, which passes everything on until the outage begins.

    It begins at ``begin``, or at the first request that ``is_try`` matches: a request that shows calcify trying the
    write, which may be a read that the write starts with. When polls send the same request, call ``begin`` before
    installing ``intercept``. With ``stored``, the request that begins it reaches the server, and only its answer is
    lost. To end it, give the proxy another ``intercept``.
    """

    def __init__(self, proxy: Proxy, settings: Settings, is_try: Callable[[Request], bool], *, stored: bool = False):
        self._proxy = proxy
        self._settings = settings
        self._is_try = is_try
        self._stored = stored
        self._begun = threading.Event()
        self._dropped: list[Request] = []
        self.saved: datetime | None = None
        """The checkpoint as the outage began."""

    def begin(self):
        self.saved = checkpoint(self._settings)
        self._begun.set()

    def intercept(self, request: Request) -> Reply | None:
        if not self._begun.is_set():
            if not self._is_try(request):
                return None
            self.begin()
            if self._stored:
                _ = self._proxy.forward(request)
        self._dropped.append(request)
        return DROPPED

    def outlasted_a_second_try(self) -> bool:
        """Whether calcify has tried a write, failed a poll, and tried that write again and failed.

        A second request alone does not show a second try, as the HTTP library may repeat one. The poll after it shows
        that it is over.
        """
        dropped = list(self._dropped)
        first = next((request for request in dropped if self._is_try(request)), None)
        if first is None:
            return False

        def tried(request: Request) -> bool:
            return self._is_try(request) and request.path == first.path

        def polled(request: Request) -> bool:
            return request.method == 'PROPFIND'

        # One iterator for all four, so that each is looked for after the one before.
        rest = iter(dropped)
        return all(any(map(expected, rest)) for expected in (tried, polled, tried, polled))
