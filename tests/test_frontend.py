"""The front end: the files served outside ``/api`` and ``/auth``, and the index page where there is no file."""

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import calcify
from calcify.api import router
from calcify.app import app
from calcify.frontend import serve_front_end

INDEX = '<!doctype html><title>index</title>'
NEW_INDEX = '<!doctype html><title>the index after an upgrade</title>'
NOT_BUILT = '<!doctype html><title>not built</title>'
ABOUT = '<!doctype html><title>about</title>'
SCRIPT = 'console.log("app")'
SECRET = 'beside the folder'

ACCEPTS = ['*/*', 'text/html']


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    """The API's routes with a front end of four files, and one more file beside its folder."""
    web = tmp_path / 'web'
    (web / 'js').mkdir(parents=True)
    _ = (web / 'index.html').write_text(INDEX)
    _ = (web / 'not-built.html').write_text(NOT_BUILT)
    _ = (web / 'about.html').write_text(ABOUT)
    _ = (web / 'js' / 'app.js').write_text(SCRIPT)
    _ = (tmp_path / 'secret.txt').write_text(SECRET)
    server = FastAPI(openapi_url=None)
    server.include_router(router)
    serve_front_end(server, web)
    return TestClient(server, follow_redirects=False)


@pytest.mark.parametrize('accept', ACCEPTS)
@pytest.mark.parametrize('path', ['/', '/chores/some-id', '/apiary', '/authors', '/js/missing.js'])
def test_a_path_with_no_file_is_the_index_page(client: TestClient, path: str, accept: str):
    response = client.get(path, headers={'Accept': accept})

    assert (response.status_code, response.text) == (200, INDEX)
    assert response.headers['content-type'].startswith('text/html')


@pytest.mark.parametrize('path', ['/', '/index.html', '/chores/some-id'])
def test_without_an_index_page_the_client_is_said_to_be_unbuilt(client: TestClient, tmp_path: Path, path: str):
    index = tmp_path / 'web' / 'index.html'
    index.unlink()

    response = client.get(path)

    assert (response.status_code, response.text) == (200, NOT_BUILT)

    # A build while the server runs is served from then on.
    _ = index.write_text(INDEX)

    assert client.get(path).text == INDEX


@pytest.mark.parametrize(
    'path',
    ['/js', '/js/', '/%00', '/' + 'a' * 300, '/%2e%2e/secret.txt', '/..%2fsecret.txt'],
    ids=['folder', 'folder-slash', 'null-byte', 'too-long', 'dots', 'slash'],
)
def test_a_path_that_can_name_no_file_of_the_folder_is_the_index_page(client: TestClient, path: str):
    response = client.get(path)

    assert (response.status_code, response.text) == (200, INDEX)


@pytest.mark.parametrize(
    ('path', 'content_type', 'text'),
    [
        ('/index.html', 'text/html', INDEX),
        ('/about.html', 'text/html', ABOUT),
        ('/js/app.js', 'text/javascript', SCRIPT),
    ],
)
def test_a_file_is_served_with_its_own_content_type(client: TestClient, path: str, content_type: str, text: str):
    response = client.get(path)

    assert (response.status_code, response.text) == (200, text)
    assert response.headers['content-type'].startswith(content_type)


@pytest.mark.parametrize(('path', 'text'), [('/', INDEX), ('/chores/some-id', INDEX), ('/js/app.js', SCRIPT)])
def test_head_answers_as_get_without_the_body(client: TestClient, path: str, text: str):
    response = client.head(path)

    assert (response.status_code, response.text) == (200, '')
    assert response.headers['content-length'] == str(len(text))


@pytest.mark.parametrize('path', ['/', '/index.html', '/admin'])
def test_the_index_page_is_checked_again_on_every_load(client: TestClient, path: str):
    response = client.get(path)
    head = client.head(path)

    assert (response.status_code, response.headers['cache-control']) == (200, 'no-cache')
    assert 'etag' in response.headers
    assert (head.status_code, head.headers) == (200, response.headers)


@pytest.mark.parametrize('path', ['/', '/index.html', '/admin'])
def test_an_unchanged_index_page_is_not_sent_again(client: TestClient, path: str):
    etag = client.get(path).headers['etag']

    response = client.get(path, headers={'If-None-Match': etag})

    assert (response.status_code, response.content) == (304, b'')
    assert response.headers['cache-control'] == 'no-cache'


@pytest.mark.parametrize('path', ['/', '/index.html', '/admin'])
def test_a_changed_index_page_is_sent_again(client: TestClient, tmp_path: Path, path: str):
    etag = client.get(path).headers['etag']
    # Of another length, so the ETag changes however coarse the file's time is.
    _ = (tmp_path / 'web' / 'index.html').write_text(NEW_INDEX)

    response = client.get(path, headers={'If-None-Match': etag})

    assert (response.status_code, response.text) == (200, NEW_INDEX)
    assert response.headers['cache-control'] == 'no-cache'


@pytest.mark.parametrize('path', ['/', '/admin'])
def test_the_unbuilt_page_is_checked_again_on_every_load(client: TestClient, tmp_path: Path, path: str):
    (tmp_path / 'web' / 'index.html').unlink()

    response = client.get(path)
    head = client.head(path)

    assert (response.status_code, response.headers['cache-control']) == (200, 'no-cache')
    assert 'etag' in response.headers
    assert (head.status_code, head.headers) == (200, response.headers)


@pytest.mark.parametrize('path', ['/', '/admin'])
def test_an_unchanged_unbuilt_page_is_not_sent_again(client: TestClient, tmp_path: Path, path: str):
    (tmp_path / 'web' / 'index.html').unlink()
    etag = client.get(path).headers['etag']

    response = client.get(path, headers={'If-None-Match': etag})

    assert (response.status_code, response.content) == (304, b'')
    assert response.headers['cache-control'] == 'no-cache'


@pytest.mark.parametrize('path', ['/about.html', '/js/app.js'])
def test_another_file_is_not_said_to_need_checking_again(client: TestClient, path: str):
    response = client.get(path)

    assert response.status_code == 200
    assert 'cache-control' not in response.headers


@pytest.mark.parametrize('method', ['POST', 'PUT', 'PATCH', 'DELETE'])
@pytest.mark.parametrize('path', ['/', '/about.html', '/chores/some-id'])
def test_another_method_is_refused(client: TestClient, method: str, path: str):
    response = client.request(method, path)

    assert response.status_code == 405
    assert response.json() == {'detail': 'Method Not Allowed'}


@pytest.mark.parametrize('accept', ACCEPTS)
@pytest.mark.parametrize('method', ['GET', 'POST'])
@pytest.mark.parametrize('path', ['/api', '/api/', '/api/no-such-call', '/auth', '/auth/no-such-call'])
def test_an_unknown_path_of_the_server_is_not_found(client: TestClient, path: str, method: str, accept: str):
    response = client.request(method, path, headers={'Accept': accept})

    assert response.status_code == 404
    assert response.json() == {'detail': 'Not Found'}
    assert 'cache-control' not in response.headers


@pytest.mark.parametrize('path', ['/api/templates', '/auth/logout'])
def test_the_wrong_method_on_a_route_is_still_refused_by_the_route(client: TestClient, path: str):
    response = client.get(path)

    assert (response.status_code, response.headers['allow']) == (405, 'POST')


def test_a_route_with_a_slash_too_many_is_still_redirected(client: TestClient):
    response = client.get('/api/me/')

    assert (response.status_code, response.headers['location']) == (307, 'http://testserver/api/me')


def test_a_websocket_outside_the_server_paths_is_closed(client: TestClient):
    with pytest.raises(WebSocketDisconnect), client.websocket_connect('/about.html'):
        pass


# Nothing is attached to the app and no cookie is sent: the front end needs neither.
@pytest.mark.parametrize('path', ['/', '/chores/some-id', '/openapi.json', '/docs', '/docs/oauth2-redirect', '/redoc'])
def test_the_app_serves_the_front_end_of_the_package(path: str):
    web = Path(calcify.__file__).parent / 'web'
    index = web / 'index.html'
    # The client is in the folder only once it has been built.
    if not index.is_file():
        index = web / 'not-built.html'

    response = TestClient(app).get(path)

    assert (response.status_code, response.content) == (200, index.read_bytes())


# The link shows it isn't the index page. Neither a script nor a refresh may send the browser on by itself.
def test_the_app_serves_the_page_for_a_failed_sign_in():
    response = TestClient(app).get('/sign-in-failed.html')

    assert response.status_code == 200
    assert response.headers['content-type'].startswith('text/html')
    assert 'href="/auth/login"' in response.text
    assert '<script' not in response.text
    assert 'http-equiv' not in response.text
