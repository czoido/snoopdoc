"""The live server: what it lets run and whom it answers."""

import json
import re
import threading
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pytest

from snoopdoc import recent
from snoopdoc.render import digest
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


@pytest.fixture
def viewer():
    """Run the live viewer tests with Chrome and uv run --with pytest --with playwright pytest."""
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(channel="chrome")
        yield browser.new_page(viewport={"width": 900, "height": 400})
        browser.close()


def test_changes_stay_pending_across_reloads_until_seen(server, viewer):
    from playwright.sync_api import expect

    doc = server.root / "plan.md"
    intro = "Introduction.\n\n" * 25
    doc.write_text(intro + "One.\n\nTwo.")
    viewer.goto(server.url + "/plan.md")
    button = viewer.locator(".snoopdoc-changes")
    doc.write_text(intro + "First edit.\n\nTwo.")
    expect(button).to_have_text("↓ 1 change")
    doc.write_text(intro + "First edit.\n\nSecond edit.")
    expect(button).to_have_text("↓ 2 changes")
    expect(viewer.locator(".snoopdoc-removed")).to_have_count(0)
    button.click()
    expect(viewer.locator(".snoopdoc-changed")).to_have_text(["First edit.", "Second edit."])
    viewer.reload()
    expect(viewer.locator(".snoopdoc-changed")).to_have_count(0)
    expect(button).to_be_hidden()


def test_deletion_marks_the_gap_until_seen(server, viewer):
    from playwright.sync_api import expect

    doc = server.root / "plan.md"
    intro = "Introduction.\n\n" * 25
    doc.write_text(intro + "Obsolete.\n\nStill here.")
    viewer.goto(server.url + "/plan.md")
    doc.write_text(intro + "Still here.")
    button = viewer.locator(".snoopdoc-changes")
    expect(button).to_have_text("↓ 1 change")
    viewer.reload()
    expect(viewer.locator(".snoopdoc-removed + p")).to_have_text("Still here.")
    button.click()
    expect(viewer.locator(".snoopdoc-removed.snoopdoc-changed")).to_have_text("1 block removed")
    viewer.reload()
    expect(viewer.locator(".snoopdoc-removed")).to_have_count(0)


def test_editing_one_repeated_paragraph_does_not_report_a_deletion(server, viewer):
    from playwright.sync_api import expect

    doc = server.root / "plan.md"
    doc.write_text("## First\n\nPending.\n\n## Second\n\nPending.")
    viewer.goto(server.url + "/plan.md")
    doc.write_text("## First\n\nDone.\n\n## Second\n\nPending.")
    expect(viewer.locator("p.snoopdoc-changed")).to_have_text("Done.")
    expect(viewer.locator(".snoopdoc-removed")).to_have_count(0, timeout=1000)


def test_live_map_limits_external_previews(server, tmp_path, tmp_path_factory, monkeypatch):
    monkeypatch.setattr(recent, "LOG", tmp_path / "cache" / "written.txt")
    other = tmp_path_factory.mktemp("other").resolve() / "other.md"
    other.write_text("# Other")
    preview = "/__snoopdoc/live/preview/" + digest(other)
    with pytest.raises(HTTPError) as error:
        get(server, preview)
    assert error.value.code == 404
    recent.remember(other.resolve(), "Writer", "abc")
    with get(server, preview) as response:
        assert "<h1>Other</h1>" in response.read().decode()
    with get(server, "/__snoopdoc/live/data?hours=1") as response:
        graph = json.load(response)
        assert any(doc["id"] == digest(other) for doc in graph["documents"])
    for hours in ("nan", "-1", "invalid"):
        with pytest.raises(HTTPError) as error:
            get(server, "/__snoopdoc/live/data?hours=" + hours)
        assert error.value.code == 400


def test_live_map_follows_edits_in_the_reader(server, viewer, tmp_path, monkeypatch):
    from playwright.sync_api import expect

    monkeypatch.setattr(recent, "LOG", tmp_path / "cache" / "written.txt")
    plan = server.root / "plan.md"
    plan.write_text("# Plan\n\n[Doc](doc.md)")
    recent.remember(plan, "Writer", "aaaa")
    recent.remember(plan, "Reviewer", "bbbb")
    viewer.goto(server.url + "/__snoopdoc/live")
    node = viewer.locator(".node").filter(has_text="plan.md")
    expect(node.locator(".badge")).to_have_text("2")
    expect(viewer.locator("#edges .writes")).to_have_count(2)
    expect(viewer.locator("#edges [marker-end]")).to_have_count(1)
    node.click()
    reader = viewer.frame_locator("iframe")
    expect(reader.locator("h1")).to_have_text("Plan")
    expect(node.locator(".badge")).to_have_count(0)
    plan.write_text("# Revised plan")
    recent.remember(plan, "Writer", "aaaa")
    expect(reader.locator("h1")).to_have_text("Revised plan")
    expect(viewer.locator("#edges [marker-end]")).to_have_count(0)
    expect(node.locator(".badge")).to_have_count(0)
    viewer.locator("#close").click()
    plan.write_text("# Final plan")
    recent.remember(plan, "Reviewer", "bbbb")
    expect(node.locator(".badge")).to_have_text("1")
    node.click()
    expect(reader.locator("h1.snoopdoc-changed")).to_have_text("Final plan")
