"""Hook events and the history shared by --live and --recent."""

import io
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from snoopdoc import hook, recent


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(recent, "LOG", tmp_path / "cache" / "written.txt")


def test_activity_keeps_edits_and_distinct_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(recent, "LOG_KEEP", 3)
    old, plan, spec = [tmp_path / name for name in ("old.md", "plan.md", "spec.md")]
    recent.LOG.parent.mkdir()
    recent.LOG.write_text(f"{old}\n{plan}\n")
    assert recent.activity(0) == []
    recent.remember(spec)
    recent.remember(plan, "Writer", "a")
    recent.remember(spec, "Reviewer", "b")
    recent.remember(spec, "Writer", "a")
    assert recent.logged() == [old, plan, spec]
    edits = recent.activity(0)
    assert [(path, label, session) for path, _, label, session in edits] == [
        (spec, "Writer", "a"), (spec, "Reviewer", "b"), (plan, "Writer", "a")]
    assert recent.activity(time.time() + 1) == []


def test_concurrent_hooks(tmp_path):
    paths = [tmp_path / f"{n}.md" for n in range(16)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(recent.remember, paths))
    assert set(recent.logged()) == set(paths)
    assert sorted(edit[0] for edit in recent.activity(0)) == sorted(paths)


def test_hook_tracks_sessions_and_respects_mode(tmp_path, monkeypatch):
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan")
    opened = []
    monkeypatch.setattr(hook, "find_server", lambda root: "local")
    monkeypatch.setattr(hook, "request_open", lambda url, path: opened.append(path))

    def send(**fields):
        event = {"cwd": str(tmp_path), "tool_input": {"file_path": doc.name}, "tool_name": "Edit",
                 "session_id": "session-one", **fields}
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(event)))
        assert hook.run_hook() == 0

    monkeypatch.setenv("SNOOPDOC_HOOK", "0")
    send()
    monkeypatch.setenv("SNOOPDOC_HOOK", "live")
    send(tool_name="Read")
    send(hook_event_name="PostToolUseFailure")
    send(tool_response={"success": False})
    assert recent.activity(0) == []
    send()
    send(agent_id="subagent")
    send(session_id="session-two", agent_name="Writer")
    assert opened == []
    monkeypatch.delenv("SNOOPDOC_HOOK")
    send()
    assert opened == [doc.resolve()]
    edits = recent.activity(0)
    assert [edit[2] for edit in edits] == ["Claude Code", "Writer", "Claude Code", "Claude Code"]
    assert edits[0][3] == edits[-1][3]
    assert len({edit[3] for edit in edits}) == 3


@pytest.mark.parametrize("mode", ["live", "1"])
def test_codex_patch_tracks_only_written_markdown(tmp_path, monkeypatch, mode):
    patch = """*** Begin Patch
*** Add File: New plan.md
+# Plan
+*** Add File: example.md
*** Update File: spec.md
@@
-Old
+New
 *** Update File: example.md
*** Update File: before.md
*** Move to: after.markdown
@@
-Draft
+Reviewed
*** Delete File: gone.md
*** Update File: tool.py
@@
-a
+b
*** End Patch"""
    expected = [tmp_path.resolve() / name for name in ("New plan.md", "spec.md", "after.markdown")]
    for path in expected + [tmp_path / name for name in ("before.md", "gone.md", "example.md", "tool.py")]:
        path.write_text("Existing file")
    event = {"hook_event_name": "PostToolUse", "tool_name": "apply_patch", "tool_input": {"command": patch},
             "cwd": str(tmp_path), "session_id": "codex-session", "agent_id": "worker"}
    opened = []
    monkeypatch.setattr(hook, "find_server", lambda root: "local")
    monkeypatch.setattr(hook, "request_open", lambda url, path: opened.append(path))
    monkeypatch.setenv("SNOOPDOC_HOOK", mode)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(event)))
    assert hook.run_hook() == 0
    edits = recent.activity(0)
    assert [path for path, _, _, _ in reversed(edits)] == expected
    assert {agent for _, _, agent, _ in edits} == {"Codex"}
    assert len({session for _, _, _, session in edits}) == 1
    assert opened == ([] if mode == "live" else expected)
