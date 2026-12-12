"""Document scope, agent attribution and the --live entry point."""

import os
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


@pytest.mark.parametrize("args, hours", [([], "1"), (["--hours", "0.25"], "0.25")])
def test_live_starts_from_an_empty_folder(root, monkeypatch, capsys, args, hours):
    start = Mock(return_value="http://127.0.0.1:1234")
    monkeypatch.setattr(cli, "find_server", lambda folder: None)
    monkeypatch.setattr(cli, "start_server", start)
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: pytest.fail("unexpected browser"))
    monkeypatch.setattr(sys, "argv", ["snoop", "--live", "--no-open", str(root), *args])
    assert cli.main() == 0
    start.assert_called_once_with(root, cli.IDLE_TIMEOUT)
    assert capsys.readouterr().out == f"http://127.0.0.1:1234/__snoopdoc/live?hours={hours}\n"
