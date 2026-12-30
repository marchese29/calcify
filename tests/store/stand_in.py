"""A small HTTP server that gives the answers a real CalDAV server won't give on request."""

import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from tests.support.caldav_client import NAMESPACES


@dataclass(frozen=True)
class Reply:
    status: int
    body: str
    content_type: str = 'application/xml; charset=utf-8'
    location: str | None = None


def multistatus(*responses: str) -> Reply:
    return Reply(207, f'<d:multistatus {NAMESPACES}>{"".join(responses)}</d:multistatus>')


def response(href: str, props: str) -> str:
    propstat = f'<d:propstat><d:prop>{props}</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat>'
    return f'<d:response><d:href>{href}</d:href>{propstat}</d:response>'


DROPPED = Reply(0, '')
"""The connection is closed instead of answered."""

CALENDAR = '<d:resourcetype><d:collection/><c:calendar/></d:resourcetype>'

type Replies = dict[str, Reply | Callable[[str], Reply] | None]


def discovery() -> Replies:
    """The three discovery answers, for an account with one list, `chores`."""
    principal = '<d:current-user-principal><d:href>/principal/</d:href></d:current-user-principal>'
    home = '<c:calendar-home-set><d:href>/home/</d:href></c:calendar-home-set>'
    return {
        '/': multistatus(response('/', principal)),
        '/principal/': multistatus(response('/principal/', home)),
        '/home/': multistatus(response('/home/chores/', CALENDAR)),
    }


class StandIn(ThreadingHTTPServer):
    """Answers each request with what `replies` has for its path, which can depend on the request's body.

    A path with None is never answered.
    """

    def __init__(self, replies: Replies):
        super().__init__(('127.0.0.1', 0), _Handler)
        self.replies = replies
        self.open_connections = 0
        self.changed = threading.Condition()
        self.stopping = threading.Event()

    @property
    def url(self) -> str:
        return f'http://127.0.0.1:{self.server_port}/'

    def count_connection(self, change: int):
        with self.changed:
            self.open_connections += change
            self.changed.notify_all()

    def wait_until_closed(self) -> bool:
        with self.changed:
            return self.changed.wait_for(lambda: self.open_connections == 0, timeout=5)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'  # keeps connections open between requests
    server: StandIn  # pyright: ignore[reportIncompatibleVariableOverride]

    def handle(self):
        self.server.count_connection(1)
        try:
            super().handle()
        finally:
            self.server.count_connection(-1)

    def do_PROPFIND(self):
        request = self.rfile.read(int(self.headers.get('Content-Length', 0))).decode()
        reply = self.server.replies[self.path]
        if callable(reply):
            reply = reply(request)
        if reply is None:
            _ = self.server.stopping.wait()
        if reply is None or reply is DROPPED:
            self.close_connection = True
            return
        body = reply.body.encode()
        self.send_response(reply.status)
        self.send_header('Content-Type', reply.content_type)
        if reply.location is not None:
            self.send_header('Location', reply.location)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        _ = self.wfile.write(body)

    def do_REPORT(self):
        self.do_PROPFIND()

    def do_GET(self):
        """python-caldav probes with a GET when a request fails before it has authenticated."""
        self.do_PROPFIND()

    def log_message(self, format: str, *args: object):
        pass


@contextmanager
def stand_in(replies: Replies) -> Generator[StandIn]:
    server = StandIn(replies)
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05})
    thread.start()
    try:
        yield server
    finally:
        server.stopping.set()
        server.shutdown()
        server.server_close()
        thread.join()
