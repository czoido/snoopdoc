"""Turning Markdown files, and folders of them, into standalone HTML pages."""

import hashlib
import html
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
from pathlib import Path
from string import Template
from typing import Callable, Dict, List, Optional
from urllib.parse import unquote, urlsplit

from ._core import to_html

TEMPLATE = Template(Path(__file__).with_name("template.html").read_text(encoding="utf-8"))
THEMES = ("auto", "light", "dark")
MARKDOWN_SUFFIXES = (".md", ".markdown")
# Skipped when there is no git to ask about ignored files, on top of hidden folders
SKIP_DIRS = {"node_modules", "__pycache__", "build", "dist", "site-packages"}
HREF = re.compile(r'href="([^"]*)"')
HEADING = re.compile(r"<h([1-6])[^>]*>(.*?)</h\1>", re.DOTALL)
# YAML front matter: a block at the very top between a --- line and a --- or ... line
FRONT_MATTER = re.compile(r"\A﻿?---[ \t]*\r?\n(.*?)^(?:---|\.\.\.)[ \t]*\r?$\n?", re.DOTALL | re.MULTILINE)
# A top-level "key: value" line in it
YAML_KEY = re.compile(r"([^\s#-][^:]*?):(?:[ \t]+(.*?))?[ \t]*$")
# A blockquote whose first line is only a GitHub alert marker, alone in its paragraph or followed by text
ALERT = re.compile(r"<blockquote>\n<p>\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\][ \t]*(</p>\n|\n)", re.IGNORECASE)
ALERT_ICONS = {
    "note": '<circle cx="8" cy="8" r="6.5"/><path d="M8 7.25v3.5M8 5h.01"/>',
    "tip": '<path d="M8 1.5A4.5 4.5 0 0 0 5.5 9.74V11h5V9.74A4.5 4.5 0 0 0 8 1.5zM6 13h4M7 15h2"/>',
    "important": '<path d="M2.5 3A1.5 1.5 0 0 1 4 1.5h8A1.5 1.5 0 0 1 13.5 3v7a1.5 1.5 0 0 1-1.5 1.5H7l-3 3v-3'
                 'A1.5 1.5 0 0 1 2.5 10zM8 4.5v3M8 9.5h.01"/>',
    "warning": '<path d="M8 2 15 14H1zM8 6.5v3M8 11.5h.01"/>',
    "caution": '<path d="M5.25 1.5h5.5l3.75 3.75v5.5l-3.75 3.75h-5.5L1.5 10.75v-5.5zM8 4.75v4M8 11h.01"/>',
}


def unquote(text: str) -> str:
    """``text`` without the quotes around it, if it is a quoted YAML string."""
    return text[1:-1] if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'" else text


def front_matter_table(yaml: str) -> str:
    """YAML front matter as a table with a row per top-level key, or as a code block when it is no plain mapping.

    Only the top level is parsed, which is all agent files and static site generators put there.
    Nested mappings, lists and literal (|) text show as they are written.
    """
    entries = []  # (key, what follows it on its line, the lines nested under it)
    for line in yaml.splitlines():
        key = YAML_KEY.match(line)
        if key:
            entries.append((unquote(key.group(1)), key.group(2) or "", []))
        elif entries:
            entries[-1][2].append(line)
        elif line.strip() and not line.startswith("#"):
            return f'<pre><code class="language-yaml">{html.escape(yaml)}</code></pre>\n'

    rows = []
    for key, value, nested in entries:
        block = textwrap.dedent("\n".join(nested)).strip("\n")
        if block and (not value or value.startswith("|")):
            cell = f"<code>{html.escape(block)}</code>"
        else:
            # Folded (>) text, and plain or quoted strings that wrap, read as one line
            text = block if value.startswith(">") else f"{value} {block}"
            cell = html.escape(unquote(" ".join(text.split())))
        rows.append(f"<tr><th>{html.escape(key)}</th><td>{cell}</td></tr>")
    if not rows:
        return ""
    return '<table class="snoopdoc-frontmatter">\n<tbody>\n' + "\n".join(rows) + "\n</tbody>\n</table>\n"


def alert_title(match: re.Match) -> str:
    """The opening of an alert blockquote, with the marker turned into an icon and a title."""
    kind = match.group(1).lower()
    icon = f'<svg viewBox="0 0 16 16" aria-hidden="true">{ALERT_ICONS[kind]}</svg>'
    # When the marker shared its paragraph with the text, that text needs a paragraph of its own
    rest = "" if match.group(2).startswith("</p>") else "<p>"
    return (f'<blockquote class="snoopdoc-alert snoopdoc-alert-{kind}">\n'
            f'<p class="snoopdoc-alert-title">{icon}{kind.title()}</p>\n{rest}')


def markdown_to_html(text: str) -> str:
    """cmark-gfm's HTML for ``text``, plus what github.com adds on top: front matter as a table and alerts."""
    table = ""
    match = FRONT_MATTER.match(text)
    if match:
        table, text = front_matter_table(match.group(1)), text[match.end():]
    return table + ALERT.sub(alert_title, to_html(text))


def digest(path: Path) -> str:
    """Short stable name for ``path``, to key temp files by it."""
    return hashlib.sha1(str(path).encode()).hexdigest()[:10]


def page(title: str, base: str, theme: str, body: str, nav: str = "", live: str = "", source: str = "") -> str:
    """A standalone HTML page around a rendered ``body``, with relative URLs resolving against ``base``.

    ``source`` is the Markdown file the page shows, for its copy path button. Index pages leave it empty.
    """
    return TEMPLATE.substitute(
        title=html.escape(title),
        base=html.escape(base),
        theme=theme,
        nav=nav,
        body=body,
        live=live,
        source=html.escape(source),
        source_name=html.escape(Path(source).name),
    )


def nav_bar(index_url: str, label: str, relative: str) -> str:
    """The line on top of a page that leads back to the index it belongs to."""
    return (f'<nav class="snoopdoc-nav"><a href="{html.escape(index_url)}">{html.escape(label)}</a>'
            f" / {html.escape(relative)}</nav>")


def render(source: Path, theme: str = "auto", output: Optional[Path] = None) -> Path:
    """Convert ``source`` to a standalone HTML file, in the temp dir unless ``output`` is given."""
    # Keyed by the full path too, so two README.md in different projects don't overwrite each other
    output = output or Path(tempfile.gettempdir()) / f"snoopdoc-{digest(source)}-{source.stem}.html"
    body = markdown_to_html(source.read_text(encoding="utf-8"))
    # <base> makes relative links and images resolve against the Markdown file's folder
    output.write_text(page(source.name, f"{source.parent.as_uri()}/", theme, body, source=str(source)),
                      encoding="utf-8")
    return output


def project_root(path: Path) -> Path:
    """Top of the git repo holding ``path``, or its folder when it is not in one."""
    folder = path if path.is_dir() else path.parent
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"],
                             cwd=folder, capture_output=True, text=True, check=True).stdout.strip()
        return Path(top).resolve()
    except (OSError, subprocess.CalledProcessError):
        return folder


def find_markdown(root: Path) -> List[Path]:
    """Markdown files under ``root``, leaving out what .gitignore ignores when ``root`` is in a git repo."""
    try:
        listed = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=root, capture_output=True, text=True, check=True,
        ).stdout
        candidates = [root / name for name in listed.split("\0") if name.lower().endswith(MARKDOWN_SUFFIXES)]
    except (OSError, subprocess.CalledProcessError):
        candidates = []
        for folder, subfolders, files in os.walk(root):
            subfolders[:] = [d for d in subfolders if not d.startswith(".") and d not in SKIP_DIRS]
            candidates += [Path(folder, f) for f in files if f.lower().endswith(MARKDOWN_SUFFIXES)]
    # --cached also lists tracked files deleted from the work tree
    return sorted(path.resolve() for path in candidates if path.is_file())


def first_heading(body: str) -> str:
    """Plain text of the first heading in a rendered page, or "" when it has none."""
    match = HEADING.search(body)
    return html.unescape(re.sub(r"<[^>]+>", "", match.group(2))).strip() if match else ""


def link_pages(body: str, folder: Path, targets: Dict[Path, Path]) -> str:
    """Point relative links whose target is in ``targets`` at the rendered page for it."""
    def replace(match):
        target, _, fragment = html.unescape(match.group(1)).partition("#")
        if not target or target.startswith("/") or urlsplit(target).scheme:
            return match.group(0)
        rendered = targets.get((folder / unquote(target)).resolve())
        if rendered is None:
            return match.group(0)
        url = rendered.as_uri() + (f"#{fragment}" if fragment else "")
        return f'href="{html.escape(url)}"'

    return HREF.sub(replace, body)


def index_body(root: Path, titles: Dict[Path, str], url_for: Callable[[Path], str]) -> str:
    """Nested lists mirroring the folders under ``root``, with files before subfolders.

    ``titles`` maps each Markdown file to its first heading, ``url_for`` gives the link to its page.
    """
    tree = {}
    for source in titles:
        node = tree
        for part in source.relative_to(root).parts[:-1]:
            node = node.setdefault(part, {})
        node[source.name] = source

    def entries(node):
        files = sorted((name for name, child in node.items() if isinstance(child, Path)), key=str.lower)
        folders = sorted((name for name, child in node.items() if isinstance(child, dict)), key=str.lower)
        out = ["<ul>"]
        for name in files:
            source = node[name]
            title = f' <span class="snoopdoc-title">{html.escape(titles[source])}</span>' if titles[source] else ""
            out.append(f'<li><a href="{html.escape(url_for(source))}">{html.escape(name)}</a>{title}</li>')
        for name in folders:
            out.append(f"<li><details open><summary>{html.escape(name)}/</summary>{entries(node[name])}</details></li>")
        out.append("</ul>")
        return "\n".join(out)

    count = f"{len(titles)} Markdown file{'s' if len(titles) != 1 else ''}"
    return f"<h1>{html.escape(root.name)}</h1>\n<p>{count}</p>\n{entries(tree)}"


def render_index(root: Path, theme: str = "auto") -> Optional[Path]:
    """Render every Markdown file under ``root`` plus an index of them, and return the index path."""
    sources = find_markdown(root)
    if not sources:
        return None
    output = Path(tempfile.gettempdir()) / f"snoopdoc-index-{digest(root)}"
    # Start clean so pages of files deleted since the last run don't linger
    shutil.rmtree(output, ignore_errors=True)
    index = output / "index.html"
    pages = {source: output / source.relative_to(root).with_suffix(".html") for source in sources}
    # Links to a folder open its README, as on GitHub
    targets = dict(pages)
    for source, rendered in pages.items():
        if source.stem.lower() == "readme":
            targets.setdefault(source.parent, rendered)

    titles = {}
    for source, rendered in pages.items():
        relative = source.relative_to(root).as_posix()
        # One file with a bad encoding should not take the whole index down
        body = markdown_to_html(source.read_text(encoding="utf-8", errors="replace"))
        titles[source] = first_heading(body)
        rendered.parent.mkdir(parents=True, exist_ok=True)
        rendered.write_text(page(relative, f"{source.parent.as_uri()}/", theme,
                                 link_pages(body, source.parent, targets), nav_bar(index.as_uri(), root.name, relative),
                                 source=str(source)),
                            encoding="utf-8")

    body = index_body(root, titles, lambda source: pages[source].as_uri())
    index.write_text(page(root.name, f"{root.as_uri()}/", theme, body), encoding="utf-8")
    return index
