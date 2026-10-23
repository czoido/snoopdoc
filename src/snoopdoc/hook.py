"""Claude Code PostToolUse hook: show the Markdown files an agent writes in the live viewer."""

import json
import os
import sys
from pathlib import Path

from .recent import remember
from .render import MARKDOWN_SUFFIXES, project_root
from .server import find_server, request_open, start_server

# Claude Code's own notes (memory, transcripts) are not worth a browser tab
IGNORED = [(Path.home() / ".claude" / "projects").resolve()]
# Servers the hook starts exit after this long without an open page
IDLE_TIMEOUT = 600


def run_hook(theme: str) -> int:
    """Handle one PostToolUse event read from stdin.

    Always succeeds: a problem in the viewer must never get in the way of the agent.
    SNOOPDOC_HOOK=0 in the environment turns it off.
    """
    try:
        event = json.load(sys.stdin)
        path = Path(event.get("tool_input", {}).get("file_path", "")).expanduser()
        if os.environ.get("SNOOPDOC_HOOK") == "0" or path.suffix.lower() not in MARKDOWN_SUFFIXES or not path.is_file():
            return 0
        path = path.resolve()
        if any(ignored in path.parents for ignored in IGNORED):
            return 0
        remember(path)
        root = project_root(path)
        url = find_server(root) or start_server(root, theme, IDLE_TIMEOUT)
        if url:
            request_open(url, path, force=False)
    except Exception:  # noqa: BLE001, see the docstring
        pass
    return 0
