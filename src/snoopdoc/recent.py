"""The Markdown files modified lately: those an agent wrote anywhere, plus those under a folder."""

import html
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Callable, List

from .render import MARKDOWN_SUFFIXES, find_markdown

# Older versions kept only the paths, newest last. Keep reading them for --recent.
LOG = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "snoopdoc" / "written.txt"
LOG_KEEP = 500


def _read(query: str, params: tuple = ()) -> list:
    database = LOG.with_name("activity.sqlite3")
    if not database.is_file():
        return []
    try:
        with closing(sqlite3.connect(database)) as db:
            return db.execute(query, params).fetchall()
    except sqlite3.Error:
        # A first hook may still be creating the tables as the live view polls.
        return []


def logged() -> List[Path]:
    legacy = LOG.read_text(encoding="utf-8").splitlines() if LOG.exists() else []
    current = [row[0] for row in _read("SELECT path FROM files ORDER BY rowid")]
    paths = [path for path in legacy if path not in current] + current
    return [Path(path) for path in paths if path.lower().endswith(MARKDOWN_SUFFIXES)][-LOG_KEEP:]


def activity(since: float) -> list[tuple[Path, float, str, str]]:
    """Hook edits since a Unix timestamp, newest first. File mtimes alone cannot identify an agent."""
    rows = _read("SELECT path, edited, agent, session FROM edits WHERE edited >= ? ORDER BY edited DESC, rowid DESC",
                 (since,))
    return [(Path(path), edited, agent, session) for path, edited, agent, session in rows]


def remember(path: Path, agent: str = "Claude Code", session: str = "") -> None:
    """Keep live edits and the last distinct Markdown paths for --recent, even across concurrent hooks."""
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(LOG.with_name("activity.sqlite3"))) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS files (path TEXT UNIQUE)")
        db.execute("CREATE TABLE IF NOT EXISTS edits (path TEXT, edited REAL, agent TEXT, session TEXT)")
        if path.suffix.lower() in MARKDOWN_SUFFIXES:
            db.execute("INSERT OR REPLACE INTO files VALUES (?)", (str(path),))
            db.execute("DELETE FROM files WHERE rowid IN "
                       "(SELECT rowid FROM files ORDER BY rowid DESC LIMIT -1 OFFSET ?)", (LOG_KEEP,))
        db.execute("INSERT INTO edits VALUES (?, ?, ?, ?)", (str(path), time.time(), agent, session))
        db.execute("DELETE FROM edits WHERE rowid <= (SELECT max(rowid) FROM edits) - ?", (LOG_KEEP,))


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
