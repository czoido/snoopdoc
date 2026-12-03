"""The live server: what it lets run and whom it answers."""

import re
import threading
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pytest

from snoopdoc.server import Server, stamp


@pytest.fixture
def server(tmp_path):
    (tmp_path / "doc.md").write_text('# Doc\n\n<img src="x" onerror="alert(1)">\n')
    (tmp_path / "page.html").write_text("<script>alert(1)</script>")
    server = Server(tmp_path.resolve(), None)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def get(server, path, method="GET", **headers):
    return urlopen(Request(server.url + path, headers=headers, method=method), timeout=5)


def post_task(server, path, index, checked, version=None):
    query = urlencode({"path": path, "index": index, "checked": checked, "version": version or stamp(path)})
    return get(server, f"/__snoopdoc/task?{query}", "POST")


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


def test_checks_tasks(server):
    tasks = server.root / "tasks.md"
    tasks.write_bytes(b"---\ntitle: T\n---\n- [ ] one\r\n  1. [X] two\r\n\n```\n- [ ] code\n```\n- [ ] three\n")
    post_task(server, tasks, 0, 1).close()
    post_task(server, tasks, 1, 0).close()
    post_task(server, tasks, 2, 1).close()
    assert tasks.read_bytes() == b"---\ntitle: T\n---\n- [x] one\r\n  1. [ ] two\r\n\n```\n- [ ] code\n```\n- [x] three\n"


@pytest.mark.parametrize("index, version", [(0, "an older version"), (1, None)])
def test_refuses_tasks_it_cannot_check(server, index, version):
    tasks = server.root / "tasks.md"
    tasks.write_text("- [ ] one\n")
    with pytest.raises(HTTPError) as error:
        post_task(server, tasks, index, 1, version)
    assert error.value.code == 409
    assert tasks.read_text() == "- [ ] one\n"


def test_writes_only_with_post(server):
    with pytest.raises(HTTPError) as error:
        get(server, "/doc.md", "POST")
    assert error.value.code == 405
