"""The live server: what it lets run and whom it answers."""

import re
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from snoopdoc.server import Server


@pytest.fixture
def server(tmp_path):
    (tmp_path / "doc.md").write_text('# Doc\n\n<img src="x" onerror="alert(1)">\n')
    (tmp_path / "page.html").write_text("<script>alert(1)</script>")
    server = Server(tmp_path.resolve(), None)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def get(server, path, **headers):
    return urlopen(Request(server.url + path, headers=headers), timeout=5)


def test_only_page_scripts_run(server):
    with get(server, "/doc.md") as response:
        policy = response.headers["Content-Security-Policy"]
        html = response.read().decode()
    nonce = re.fullmatch(r"script-src 'nonce-(\S+)' 'strict-dynamic'; object-src 'none'; base-uri 'none'", policy)[1]
    assert html.count("<script") == html.count(f'<script nonce="{nonce}">') == 6
    assert '<img src="x" onerror="alert(1)">' in html


def test_index_copies_folder_path(server):
    with get(server, "/") as response:
        assert f'data-path="{server.root}"' in response.read().decode()


def test_other_files_are_sandboxed(server):
    with get(server, "/page.html") as response:
        assert response.headers["Content-Security-Policy"] == "sandbox"


@pytest.mark.parametrize("headers", [{"Host": "example.com"}, {"Sec-Fetch-Site": "same-site"}])
def test_refuses_other_sites(server, headers):
    with pytest.raises(HTTPError) as error:
        get(server, "/doc.md", **headers)
    assert error.value.code == 403
