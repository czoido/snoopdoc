"""Document scope, agent attribution and the --live entry point."""

import os
import subprocess
import sys
import time
from unittest.mock import Mock

import pytest

from snoopdoc import cli, recent
from snoopdoc.live import LiveGraph, external_document
from snoopdoc.render import digest


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(recent, "LOG", tmp_path / "cache" / "written.txt")
    folder = tmp_path.resolve() / "project"
    folder.mkdir()
    return folder


def test_live_includes_one_hop_of_inactive_documents(root):
    plan, spec, notes = [root / name for name in ("plan.md", "spec.md", "notes.md")]
    plan.write_text("# Plan\n\n[Spec](spec.md)")
    spec.write_text("[Notes](notes.md)")
    notes.write_text("# Notes")
    old = time.time() - 7200
    for path in (spec, notes):
        os.utime(path, (old, old))
    graph = LiveGraph(root)
    files = [plan, spec, notes, root / "missing.md"]
    active, context = graph.snapshot(files, 1)["documents"]
    assert active["title"] == "Plan" and active["edits"] == []
    assert active["links"] == [context["id"]]
    assert context["name"] == "spec.md" and context["context"] and context["links"] == []
    assert {doc["name"] for doc in graph.snapshot(files, 3)["documents"] if not doc["context"]} == {
        "plan.md", "spec.md", "notes.md",
    }
    plan.write_text("# Updated")
    assert [doc["title"] for doc in graph.snapshot(files, 1)["documents"]] == ["Updated"]


def test_external_document_requires_a_hook_and_keeps_each_session(root):
    plan = root / "plan.md"
    other = root.parent / "plan.md"
    plan.write_text("[Other](../plan.md)")
    other.write_text("# Other")
    graph = LiveGraph(root)
    files = [plan, other]
    local, = graph.snapshot(files, 1)["documents"]
    assert local["links"] == [] and not local["external"]
    assert external_document(digest(other)) is None

    recent.remember(other, "Writer", "one")
    recent.remember(other, "Reviewer", "two")
    by_id = {doc["id"]: doc for doc in graph.snapshot(files, 1)["documents"]}
    external = by_id[digest(other)]
    assert external["external"] and external_document(external["id"]) == other
    assert by_id[local["id"]]["links"] == [external["id"]]
    assert [(edit["agent"], edit["session"]) for edit in external["edits"]] == [
        ("Reviewer", "two"), ("Writer", "one")]
    other.unlink()
    assert external_document(external["id"]) is None
    assert graph.snapshot(files, 1)["documents"] == [local]


def test_old_hook_path_cannot_be_redirected(root):
    original, replacement = root.parent / "old.md", root.parent / "new.md"
    original.write_text("Old")
    recent.remember(original)
    original.unlink()
    replacement.write_text("New")
    try:
        original.symlink_to(replacement)
    except OSError:
        pytest.skip("Symlink creation unavailable")
    assert LiveGraph(root).snapshot([], 1)["documents"] == []
    assert external_document(digest(original)) is None


def test_file_filters_apply_to_links_and_unrelated_hook_events(root):
    plan, script, other = root / "plan.md", root / "run.PY", root.parent / "data.csv"
    plan.write_text("[Run](run.PY)")
    script.write_text("print(1)")
    other.write_text("a,b")
    (root / "Makefile").touch()
    (root / ".env").touch()
    graph = LiveGraph(root)
    files = graph.discover(0)
    assert graph.preview_path(digest(other)) is None
    assert graph.preview_path(digest(root / ".env")) is None
    recent.remember(other, "Codex", "one")
    assert graph.preview_path(digest(other)) == other
    default, = graph.snapshot(files, 1)["documents"]
    assert default["name"] == plan.name and default["links"] == []
    selected = graph.snapshot(files, 1, ("py", "csv"))["documents"]
    assert {(doc["group"], doc["external"]) for doc in selected} == {("Python", False), ("Data", True)}
    all_files = {doc["name"]: doc for doc in graph.snapshot(files, 1, ())["documents"]}
    assert set(all_files) == {"plan.md", "run.PY", "Makefile", "data.csv"}
    assert all_files["plan.md"]["links"] == [digest(script)]


def test_discovery_finds_new_files_in_nested_repositories(root):
    graph = LiveGraph(root)
    assert graph.discover(0) == []
    for name in ("backend", "client"):
        repo = root / name
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        (repo / ".gitignore").write_text("ignored.py\n")
        (repo / "ignored.py").touch()
        (repo / "run.py").touch()
    files = graph.discover(0)
    docs = graph.snapshot(files, 1, ("py",))["documents"]
    assert {doc["localPath"] for doc in docs} == {"backend/run.py", "client/run.py"}
    assert {doc["projectId"] for doc in docs} == {digest(root / name) for name in ("backend", "client")}
    assert all(doc["path"] == "run.py" for doc in docs)


def test_new_data_file_connects_to_unchanged_python_source(root):
    graph = LiveGraph(root)
    script = root / "chart.py"
    script.write_text('df = pd.read_csv("daily.csv")')
    first, = graph.snapshot(graph.discover(0), 1, ())["documents"]
    assert first["links"] == []
    data = root / "daily.csv"
    data.write_text("count\n12")
    current = {doc["id"]: doc for doc in graph.snapshot(graph.discover(0), 1, ())["documents"]}
    assert current[first["id"]]["links"] == [digest(data)]


def test_cached_preview_rechecks_symlinks(root):
    source, other = root / "run.py", root.parent / "outside.py"
    source.touch()
    other.touch()
    graph = LiveGraph(root)
    files = graph.discover(0)
    assert graph.preview_path(digest(source)) == source
    source.unlink()
    try:
        source.symlink_to(other)
    except OSError:
        pytest.skip("Symlink creation unavailable")
    assert graph.preview_path(digest(source)) is None
    assert graph.snapshot(files, 1, ())["documents"] == []


@pytest.mark.parametrize("args, query", [
    ([], "hours=1"),
    (["--hours", "0.25"], "hours=0.25"),
    (["--all"], "hours=1&all=1"),
    (["--include", ".MD, py,md,c++"], "hours=1&include=md,py,c%2B%2B"),
])
def test_live_starts_from_an_empty_folder(root, monkeypatch, capsys, args, query):
    start = Mock(return_value="http://127.0.0.1:1234")
    monkeypatch.setattr(cli, "find_server", lambda folder: None)
    monkeypatch.setattr(cli, "start_server", start)
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: pytest.fail("unexpected browser"))
    monkeypatch.setattr(sys, "argv", ["snoop", "--live", "--no-open", str(root), *args])
    assert cli.main() == 0
    start.assert_called_once_with(root, cli.IDLE_TIMEOUT)
    assert capsys.readouterr().out == f"http://127.0.0.1:1234/__snoopdoc/live?{query}\n"


@pytest.mark.parametrize("args", [
    ["--include", "py"], ["--recent", "--all"], ["--live", "--all", "--include", "md"],
    ["--live", "--include", "md,,py"], ["--live", "--include", "../data"], ["--live", "--include", ""],
])
def test_invalid_filters_fail_before_starting_a_server(root, monkeypatch, args):
    monkeypatch.setattr(cli, "find_server", lambda folder: pytest.fail("unexpected server lookup"))
    monkeypatch.setattr(sys, "argv", ["snoop", str(root), *args])
    with pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 2
