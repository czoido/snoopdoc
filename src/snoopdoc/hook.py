"""PostToolUse hook for files written by Claude Code and Codex."""

import hashlib
import json
import os
import sys
from pathlib import Path

from .formats import excluded
from .recent import remember
from .render import MARKDOWN_SUFFIXES, project_root
from .server import IDLE_TIMEOUT, find_server, request_open, start_server

# Claude Code's own notes (memory, transcripts) are not worth a browser tab
IGNORED = [(Path.home() / ".claude" / "projects").resolve()]


def patch_paths(command: str) -> list[str]:
    """Read Codex patch headers. Hunk content always has a leading space, + or -."""
    lines = command.strip().splitlines()
    if not lines or lines[0] != "*** Begin Patch" or lines[-1] != "*** End Patch":
        return []
    paths = []
    for i, line in enumerate(lines):
        if line.startswith("*** Add File: "):
            paths.append(line.removeprefix("*** Add File: "))
        elif line.startswith("*** Update File: "):
            if lines[i + 1].startswith("*** Move to: "):
                paths.append(lines[i + 1].removeprefix("*** Move to: "))
            else:
                paths.append(line.removeprefix("*** Update File: "))
    return paths


def run_hook() -> int:
    """Handle one PostToolUse event read from stdin.

    Always succeeds: a problem in the viewer must never get in the way of the agent.
    SNOOPDOC_HOOK=0 turns it off. SNOOPDOC_HOOK=live records edits without opening tabs.
    """
    try:
        mode = os.environ.get("SNOOPDOC_HOOK")
        if mode == "0":
            return 0
        event = json.load(sys.stdin)
        if event.get("hook_event_name", "PostToolUse") != "PostToolUse":
            return 0
        response = event.get("tool_response")
        if isinstance(response, dict) and (response.get("is_error") or response.get("error")
                                           or response.get("success") is False):
            return 0
        tool = event.get("tool_name", "Write")
        inputs = event.get("tool_input", {})
        if tool == "apply_patch":
            paths = patch_paths(inputs.get("command", ""))
            default_agent = "Codex"
        elif tool in ("Write", "Edit", "MultiEdit"):
            paths = [inputs.get("file_path", "")]
            default_agent = "Claude Code"
        else:
            return 0
        labels = (event.get("agent_name"), event.get("agent_type"), event.get("agent"))
        agent = next((name.strip()[:64] for name in labels if isinstance(name, str) and name.strip()), default_agent)
        # Keep identifiers local to the hook. An unnamed session shares its agent's identity.
        identity = json.dumps([agent, event.get("session_id"), event.get("agent_id")])
        session = hashlib.sha256(identity.encode()).hexdigest()[:16]
        cwd = Path(event.get("cwd", ".")).resolve()
        written = {}
        for name in paths:
            try:
                candidate = cwd / Path(name).expanduser()
                path = Path(os.path.abspath(candidate))
                # macOS tools use both spellings of the system temp directories.
                if sys.platform == "darwin" and (path.is_relative_to("/tmp") or path.is_relative_to("/var")):
                    path = Path("/private") / path.relative_to("/")
                if excluded(path) or not path.is_file() or candidate.resolve(strict=True) != path:
                    continue
            except (OSError, RuntimeError, ValueError):
                continue
            if path in written or any(ignored in path.parents for ignored in IGNORED):
                continue
            remember(path, agent, session)
            written[path] = None
        if mode != "live":
            for path in written:
                if path.suffix.lower() not in MARKDOWN_SUFFIXES:
                    continue
                root = project_root(path)
                url = find_server(root) or start_server(root, IDLE_TIMEOUT)
                if url:
                    request_open(url, path)
    except Exception:  # noqa: BLE001, see the docstring
        pass
    return 0
