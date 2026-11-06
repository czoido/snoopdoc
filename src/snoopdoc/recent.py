"""The Markdown files modified lately: those an agent wrote anywhere, plus those under a folder."""

import html
import os
import time
from pathlib import Path
from typing import Callable, List

from .render import find_markdown

# Files the Claude Code hook saw an agent write, newest last
LOG = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "snoopdoc" / "written.txt"
LOG_KEEP = 500


def logged() -> List[Path]:
    return [Path(line) for line in LOG.read_text(encoding="utf-8").splitlines()] if LOG.exists() else []


def remember(path: Path) -> None:
    """Note that an agent wrote ``path``, so --recent finds it wherever it is."""
    LOG.parent.mkdir(parents=True, exist_ok=True)
    lines = [line for line in map(str, logged()) if line != str(path)][-(LOG_KEEP - 1):] + [str(path)]
    LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")


def recent_files(root: Path, hours: float) -> List[Path]:
    """Markdown files modified in the last ``hours``, those agents wrote plus those under ``root``, newest first."""
    since = time.time() - hours * 3600
    stamped = []
    for path in set(logged()) | set(find_markdown(root)):
        try:
            modified = path.stat().st_mtime
        except OSError:
            continue
        if modified >= since:
            stamped.append((modified, path))
    return [path for _, path in sorted(stamped, reverse=True)]


def age(seconds: float) -> str:
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)} h ago"
    return f"{int(seconds // 86400)} d ago"


def recent_body(files: List[Path], hours: float, url_for: Callable[[Path], str], title_for: Callable[[Path], str]) -> str:
    """The list of ``files``, each with its first heading, its folder and how long ago it changed."""
    now = time.time()
    items = []
    for source in files:
        # Shown by folder, ~ for the home folder, as these can come from anywhere
        folder = f"~/{source.parent.relative_to(Path.home())}" if Path.home() in source.parents else str(source.parent)
        title = title_for(source)
        items.append(
            f'<li><a href="{html.escape(url_for(source))}">{html.escape(source.name)}</a>'
            + (f' <span class="snoopdoc-title">{html.escape(title)}</span>' if title else "")
            + f'<br><span class="snoopdoc-meta">{html.escape(folder)} · {age(now - source.stat().st_mtime)}</span></li>'
        )
    return (f"<h1>Recent Markdown</h1>\n<p>Modified in the last {hours:g} h, newest first</p>\n"
            "<ul>\n" + "\n".join(items) + "\n</ul>")
