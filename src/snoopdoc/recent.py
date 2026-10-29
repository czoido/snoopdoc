"""The Markdown files modified lately: those an agent wrote anywhere, plus those under a folder."""

import html
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import List, Optional

from .render import digest, find_markdown, first_heading, markdown_to_html, nav_bar, page

# Files the Claude Code hook saw an agent write, newest last
LOG = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "snoopdoc" / "written.txt"
LOG_KEEP = 500


def remember(path: Path) -> None:
    """Note that an agent wrote ``path``, so --recent finds it wherever it is."""
    LOG.parent.mkdir(parents=True, exist_ok=True)
    lines = LOG.read_text(encoding="utf-8").splitlines() if LOG.exists() else []
    lines = [line for line in lines if line != str(path)][-(LOG_KEEP - 1):] + [str(path)]
    LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")


def recent_files(root: Path, hours: float) -> List[Path]:
    """Markdown files modified in the last ``hours``, those agents wrote plus those under ``root``, newest first."""
    since = time.time() - hours * 3600
    logged = [Path(line) for line in LOG.read_text(encoding="utf-8").splitlines()] if LOG.exists() else []
    stamped = []
    for path in set(logged) | set(find_markdown(root)):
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


def render_recent(root: Path, hours: float, theme: str = "auto") -> Optional[Path]:
    """Render the files ``recent_files`` finds plus a page listing them, and return that page."""
    sources = recent_files(root, hours)
    if not sources:
        return None
    output = Path(tempfile.gettempdir()) / "snoopdoc-recent"
    shutil.rmtree(output, ignore_errors=True)
    output.mkdir()
    index = output / "index.html"
    now = time.time()

    items = []
    for source in sources:
        # Shown by folder, ~ for the home folder, as these can come from anywhere
        folder = f"~/{source.parent.relative_to(Path.home())}" if Path.home() in source.parents else str(source.parent)
        body = markdown_to_html(source.read_text(encoding="utf-8", errors="replace"))
        rendered = output / f"{digest(source)}-{source.stem}.html"
        rendered.write_text(page(source.name, f"{source.parent.as_uri()}/", theme, body,
                                 nav_bar(index.as_uri(), "Recent", f"{folder}/{source.name}"), source=str(source)),
                            encoding="utf-8")
        title = first_heading(body)
        items.append(
            f'<li><a href="{html.escape(rendered.as_uri())}">{html.escape(source.name)}</a>'
            + (f' <span class="snoopdoc-title">{html.escape(title)}</span>' if title else "")
            + f'<br><span class="snoopdoc-meta">{html.escape(folder)} · {age(now - source.stat().st_mtime)}</span></li>'
        )

    body = (f"<h1>Recent Markdown</h1>\n<p>Modified in the last {hours:g} h, newest first</p>\n"
            "<ul>\n" + "\n".join(items) + "\n</ul>")
    index.write_text(page("Recent Markdown", f"{output.as_uri()}/", theme, body), encoding="utf-8")
    return index
