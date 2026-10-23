"""Turning Markdown files, and folders of them, into standalone HTML pages."""

import hashlib
import html
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from string import Template
from typing import Callable, Dict, List, Optional
from urllib.parse import unquote, urlsplit

from ._core import to_html

TEMPLATE = Template(Path(__file__).with_name("template.html").read_text(encoding="utf-8"))
COLOR_SCHEMES = {"auto": "light dark", "light": "light", "dark": "dark"}
MARKDOWN_SUFFIXES = (".md", ".markdown")
# Skipped when there is no git to ask about ignored files, on top of hidden folders
SKIP_DIRS = {"node_modules", "__pycache__", "build", "dist", "site-packages"}
HREF = re.compile(r'href="([^"]*)"')
HEADING = re.compile(r"<h([1-6])[^>]*>(.*?)</h\1>", re.DOTALL)


def digest(path: Path) -> str:
    """Short stable name for ``path``, to key temp files by it."""
    return hashlib.sha1(str(path).encode()).hexdigest()[:10]


def page(title: str, base: str, theme: str, body: str, nav: str = "", live: str = "") -> str:
    """A standalone HTML page around a rendered ``body``, with relative URLs resolving against ``base``."""
    return TEMPLATE.substitute(
        title=html.escape(title),
        base=html.escape(base),
        color_scheme=COLOR_SCHEMES[theme],
        nav=nav,
        body=body,
        live=live,
    )


def nav_bar(index_url: str, label: str, relative: str) -> str:
    """The line on top of a page that leads back to the index it belongs to."""
    return (f'<nav class="snoopdoc-nav"><a href="{html.escape(index_url)}">{html.escape(label)}</a>'
            f" / {html.escape(relative)}</nav>")


def render(source: Path, theme: str = "light", output: Optional[Path] = None) -> Path:
    """Convert ``source`` to a standalone HTML file, in the temp dir unless ``output`` is given."""
    # Keyed by the full path too, so two README.md in different projects don't overwrite each other
    output = output or Path(tempfile.gettempdir()) / f"snoopdoc-{digest(source)}-{source.stem}.html"
    body = to_html(source.read_text(encoding="utf-8"))
    # <base> makes relative links and images resolve against the Markdown file's folder
    output.write_text(page(source.name, f"{source.parent.as_uri()}/", theme, body), encoding="utf-8")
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


def render_index(root: Path, theme: str = "light") -> Optional[Path]:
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
        body = to_html(source.read_text(encoding="utf-8", errors="replace"))
        titles[source] = first_heading(body)
        rendered.parent.mkdir(parents=True, exist_ok=True)
        rendered.write_text(page(relative, f"{source.parent.as_uri()}/", theme,
                                 link_pages(body, source.parent, targets), nav_bar(index.as_uri(), root.name, relative)),
                            encoding="utf-8")

    body = index_body(root, titles, lambda source: pages[source].as_uri())
    index.write_text(page(root.name, f"{root.as_uri()}/", theme, body), encoding="utf-8")
    return index
