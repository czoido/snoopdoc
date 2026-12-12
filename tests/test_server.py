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


@pytest.fixture
def live_files(server, monkeypatch, tmp_path_factory):
    monkeypatch.setattr(recent, "LOG", tmp_path_factory.mktemp("activity") / "written.txt")

    def files(**filters):
        with get(server, "/__snoopdoc/live/data?" + urlencode(filters)) as response:
            return {doc["name"]: doc for doc in json.load(response)["documents"]}

    return files


def test_live_filters_local_and_hook_files(server, live_files, tmp_path_factory):
    (server.root / "results.CSV").write_text("value\n42")
    (server.root / "LICENSE").write_text("Example")
    (server.root / ".env").write_text("PRIVATE")
    other = tmp_path_factory.mktemp("other").resolve() / "compute.py"
    other.write_text("answer = 42")
    recent.remember(other, "Writer", "abc")

    assert set(live_files()) == {"doc.md"}
    files = live_files(include=".Py,csv")
    assert set(files) == {"compute.py", "results.CSV"}
    assert files["compute.py"]["external"] and files["compute.py"]["group"] == "Python"
    assert files["results.CSV"]["group"] == "Data"
    assert set(live_files(all=1)) == {"doc.md", "page.html", "results.CSV", "LICENSE", "compute.py"}
    with pytest.raises(HTTPError) as error:
        live_files(include="md,../py")
    assert error.value.code == 400
    with get(server, "/__snoopdoc/live/preview/" + files["compute.py"]["id"]) as response:
        assert '<code class="language-python">answer = 42</code>' in response.read().decode()


def test_live_preview_shows_html_as_source(server, live_files):
    identifier = live_files(include="html")["page.html"]["id"]
    with get(server, "/__snoopdoc/live/preview/" + identifier) as response:
        assert response.headers.get_content_type() == "text/html"
        assert "script-src 'nonce-" in response.headers["Content-Security-Policy"]
        body = response.read().decode()
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body
        assert "<script>alert(1)</script>" not in body
        assert f'data-version="{stamp(server.root / "page.html")}"' in body
    with pytest.raises(HTTPError) as error:
        get(server, "/__snoopdoc/live/media/" + identifier)
    assert error.value.code == 404


@pytest.mark.parametrize("filename,content,mime,tag", [
    ("drawing.svg", b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', "image/svg+xml", "img"),
    ("report.pdf", b"%PDF-1.7\n%%EOF", "application/pdf", "iframe"),
])
def test_live_media_embeds_original_bytes(server, live_files, filename, content, mime, tag):
    (server.root / filename).write_bytes(content)
    identifier = live_files(all=1)[filename]["id"]
    media = "/__snoopdoc/live/media/" + identifier
    with get(server, "/__snoopdoc/live/preview/" + identifier) as response:
        assert re.search(fr'<{tag} [^>]*src="{media}"', response.read().decode())
    with get(server, media) as response:
        assert response.headers.get_content_type() == mime
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        if tag == "img":
            assert "sandbox" in response.headers["Content-Security-Policy"]
        assert response.read() == content


def test_live_rejects_bad_media_and_unavailable_files(server, live_files):
    invalid = server.root / "invalid.pdf"
    invalid.write_bytes(b"Not a PDF")
    private = server.root / ".env"
    private.write_text("PRIVATE")
    identifier = live_files(all=1)[invalid.name]["id"]
    with pytest.raises(HTTPError) as error:
        get(server, "/__snoopdoc/live/media/" + identifier)
    assert error.value.code == 415
    invalid.unlink()
    for route in ("preview", "media"):
        for target in (identifier, digest(private), "page.html", "..%2Fpage.html"):
            with pytest.raises(HTTPError) as error:
                get(server, f"/__snoopdoc/live/{route}/{target}")
            assert error.value.code == 404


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


def test_live_filter_and_table_refresh(server, viewer, live_files):
    from playwright.sync_api import expect

    data = server.root / "sales.csv"
    data.write_text("month,total\nJune,64\n")
    (server.root / "chart.py").write_text('table = pd.read_csv("sales.csv")')
    viewer.goto(server.url + "/__snoopdoc/live?hours=1")
    rows = viewer.locator("#files .row")
    expect(rows).to_have_count(1)
    viewer.locator("#types summary").click()
    viewer.get_by_label("Python", exact=True).check()
    viewer.get_by_role("button", name=".csv", exact=True).click()
    expect(rows).to_have_count(3)
    expect(viewer.locator("#edges [marker-end]")).to_have_count(1)
    viewer.keyboard.press("Escape")
    viewer.select_option("#hours", "6")
    viewer.reload()
    expect(rows).to_have_count(3)
    expect(viewer.locator("#hours")).to_have_value("6")
    csv = rows.filter(has_text="sales.csv")
    csv.click()
    reader = viewer.frame_locator("#reader iframe")
    expect(reader.locator("td")).to_have_text(["June", "64"])
    data.write_text("month,total\nJuly,72\n")
    expect(reader.locator("td")).to_have_text(["July", "72"])
    expect(csv.locator(".badge")).to_have_count(0)


def test_live_map_preserves_zoom_and_focus_on_updates(server, viewer, live_files):
    from playwright.sync_api import expect

    viewer.goto(server.url + "/__snoopdoc/live")
    doc = viewer.locator(".node").filter(has_text="doc.md").locator(".core")
    expect(doc).to_be_visible()
    viewer.locator("#plus").click()
    viewer.mouse.move(380, 240)
    viewer.mouse.down()
    viewer.mouse.move(410, 260)
    viewer.mouse.up()
    zoom = viewer.locator("#zoom").inner_text()
    before = doc.bounding_box()

    plan = server.root / "plan.md"
    plan.write_text("[Doc](doc.md)")
    recent.remember(plan, "Writer", "aaaa")
    expect(viewer.locator("#edges [marker-end]")).to_have_count(1)
    expect(viewer.locator("#zoom")).to_have_text(zoom)
    assert doc.bounding_box() == pytest.approx(before, abs=1)

    viewer.locator("#search").fill("plan.md")
    expect(viewer.locator(".node:not(.agent)")).to_be_in_viewport()
    expect(viewer.locator("#zoom")).to_have_text(zoom)
    viewer.locator("#fit").click()
    expect(viewer.locator("#zoom")).not_to_have_text(zoom)


def test_live_project_focus_survives_updates_and_fit_restores_overview(server, viewer, live_files, tmp_path_factory):
    from playwright.sync_api import expect

    other = tmp_path_factory.mktemp("reports").resolve()
    report = other / "report.md"
    report.write_text("# Report")
    recent.remember(report, "Writer", "aaaa")
    viewer.emulate_media(reduced_motion="reduce")
    viewer.goto(server.url + "/__snoopdoc/live")
    project = viewer.get_by_role("button", name=f"Focus project {other.name}")
    expect(project).to_be_visible()
    zoom = viewer.locator("#zoom")
    overview = zoom.inner_text()
    project.press("Enter")
    expect(project).to_have_attribute("aria-current", "true")
    area = viewer.locator(".project-area[aria-current=true]")
    expect(area).to_have_text(other.name)
    expect(area).to_be_in_viewport(ratio=0.999)
    region, canvas = area.bounding_box(), viewer.locator("#map").bounding_box()
    for axis, size in (("x", "width"), ("y", "height")):
        center = canvas[axis] + canvas[size] / 2
        assert region[axis] + region[size] / 2 == pytest.approx(center, abs=12)
    focused = zoom.inner_text()
    assert int(focused.rstrip("%")) > int(overview.rstrip("%"))
    expect(viewer.locator("#files .row")).to_have_count(2)
    expect(viewer.locator("#reader")).to_be_hidden()

    plan = server.root / "plan.md"
    plan.write_text("[Doc](doc.md)")
    recent.remember(plan, "Reviewer", "bbbb")
    expect(viewer.locator("#files .row")).to_have_count(3)
    expect(zoom).to_have_text(focused)
    expect(area).to_have_text(other.name)
    expect(area).to_be_in_viewport(ratio=0.999)

    viewer.get_by_role("button", name="Fit graph").click()
    expect(area).to_have_count(0)
    expect(zoom).not_to_have_text(focused)
    for project_area in viewer.locator(".project-area").all():
        expect(project_area).to_be_in_viewport(ratio=0.999)


def test_live_hover_ignores_quick_passes_and_keeps_files_visible(server, viewer, live_files):
    from playwright.sync_api import expect

    (server.root / "plan.md").write_text("[Doc](doc.md)")
    (server.root / "notes.md").write_text("# Notes")
    viewer.clock.install(time="2026-01-01T00:00:00Z")
    viewer.clock.pause_at("2026-01-01T00:00:01Z")
    viewer.goto(server.url + "/__snoopdoc/live")
    plan = viewer.locator("#files .row").filter(has_text="plan.md")
    notes = viewer.locator(".node").filter(has_text="notes.md")
    active = viewer.locator("#edges .active")
    background = viewer.locator("#folder")

    plan.hover()
    viewer.clock.run_for(50)
    background.hover()
    viewer.clock.run_for(100)
    expect(active).to_have_count(0)

    plan.hover()
    viewer.clock.run_for(300)
    expect(active).to_have_count(1)
    expect(notes).to_have_css("opacity", "1")
    notes.hover()
    viewer.clock.run_for(50)
    expect(active).to_have_count(1)
    viewer.clock.run_for(300)
    expect(viewer.locator(".node.current")).to_contain_text("notes.md")
    background.hover()
    viewer.clock.run_for(50)
    expect(viewer.locator(".node.current")).to_contain_text("notes.md")
    viewer.clock.run_for(300)
    expect(viewer.locator(".node.current")).to_have_count(0)
