"""Turning Markdown into HTML pages, and finding the Markdown files of a project."""

import hashlib
import html
import os
import re
import subprocess
import textwrap
from html.parser import HTMLParser
from pathlib import Path
from string import Template
from typing import Callable, Dict, Iterator, List, Optional, Tuple
from urllib.parse import unquote as url_unquote, urlsplit

import cmarkgfm

# The extensions github.com enables. github_flavored_markdown_to_html would add CMARK_OPT_GITHUB_PRE_LANG,
# which drops the language-* class the page uses for highlighting and Mermaid.
EXTENSIONS = ["table", "strikethrough", "autolink", "tagfilter", "tasklist"]
# Raw HTML is kept because the input is a local file the user chose to open.
# tagfilter still neutralizes <script>, <iframe> and the like, as GitHub does.
OPTIONS = cmarkgfm.Options.CMARK_OPT_UNSAFE | cmarkgfm.Options.CMARK_OPT_FOOTNOTES

TEMPLATE = Template(Path(__file__).with_name("template.html").read_text(encoding="utf-8"))
MARKDOWN_SUFFIXES = (".md", ".markdown")
# Skipped when there is no git to ask about ignored files, on top of hidden folders
SKIP_DIRS = {"node_modules", "__pycache__", "build", "dist", "site-packages", "venv"}
HEADING = re.compile(r"<h([1-6])[^>]*>(.*?)</h\1>", re.DOTALL)
# YAML front matter: a block at the very top between a --- line and a --- or ... line
FRONT_MATTER = re.compile(r"\A﻿?---[ \t]*\r?\n(.*?)^(?:---|\.\.\.)[ \t]*\r?$\n?", re.DOTALL | re.MULTILINE)
# A top-level "key: value" line in it
YAML_KEY = re.compile(r"([^\s#-][^:]*?):(?:[ \t]+(.*?))?[ \t]*$")
# A task list item in cmark-gfm's HTML with source positions, which give the line and column of its marker
TASK_ITEM = re.compile(r'<li data-sourcepos="(\d+):(\d+)-[^"]*"><input type="checkbox"')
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
    return table + ALERT.sub(alert_title, cmarkgfm.markdown_to_html_with_extensions(text, OPTIONS, EXTENSIONS))


class _DocumentLinks(HTMLParser):
    """Collect anchors and optionally image sources from rendered Markdown."""

    def __init__(self, images: bool):
        super().__init__()
        self.images = images
        self.hrefs = []
        self.code_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("pre", "code"):
            self.code_depth += 1
        if not self.code_depth and (tag == "a" or (self.images and tag == "img")):
            href = dict(attrs).get("href" if tag == "a" else "src")
            if href:
                self.hrefs.append(href)

    def handle_endtag(self, tag):
        if tag in ("pre", "code") and self.code_depth:
            self.code_depth -= 1


def markdown_links(source: Path, body: str, *, all_files: bool = False) -> List[Path]:
    """Relative links in reading order. By default only include links to Markdown documents."""
    parser = _DocumentLinks(images=all_files)
    parser.feed(body)
    parser.close()
    source = source.resolve()
    links = {}
    for href in parser.hrefs:
        try:
            url = urlsplit(href.strip())
            relative = url_unquote(url.path, errors="strict")
            if url.scheme or url.netloc or not relative or relative.startswith(("/", "\\")):
                continue
            path = Path(relative)
            if path.anchor or (not all_files and path.suffix.lower() not in MARKDOWN_SUFFIXES):
                continue
            target = (source.parent / path).resolve()
        except (ValueError, OSError, RuntimeError):  # Malformed URL, invalid path or symlink loop
            continue
        if target != source:
            links[target] = None
    return list(links)


def task_positions(text: str) -> List[Tuple[int, int]]:
    """Line and column, from 1, of the marker of each task list item in ``text``, in the order of their checkboxes."""
    # Front matter gives way to as many blank lines, so the lines after it keep their numbers
    text = FRONT_MATTER.sub(lambda match: "\n" * match.group(0).count("\n"), text)
    body = cmarkgfm.markdown_to_html_with_extensions(text, OPTIONS | cmarkgfm.Options.CMARK_OPT_SOURCEPOS, EXTENSIONS)
    return [(int(line), int(column)) for line, column in TASK_ITEM.findall(body)]


def digest(path: Path) -> str:
    """Short stable name for ``path``, to key temp files by it."""
    return hashlib.sha1(str(path).encode()).hexdigest()[:10]


def page(title: str, body: str, nav: str = "", live: str = "", source: str = "", theme: str = "auto",
         nonce: str = "", committed: str = "", version: str = "") -> str:
    """An HTML page around a rendered ``body``, whose scripts carry ``nonce``.

    ``source`` is the Markdown file or the folder the page shows, for its copy path button.
    ``committed`` is the rendered body of that file as of the last commit, when it has changed since.
    """
    return TEMPLATE.substitute(
        title=html.escape(title),
        theme=theme,
        nonce=nonce,
        nav=nav,
        body=body,
        live=live,
        source=html.escape(source),
        source_name=html.escape(Path(source).name),
        version=html.escape(version),
        committed=f'<template id="snoopdoc-committed">\n{committed}</template>' if committed else "",
    )


def nav_bar(root: Path, path: Path, url_for: Callable[[Path], str]) -> str:
    """The line on top of the page for ``path``, with a link to each folder from ``root`` down to it."""
    folder, links = root, [f'<a href="{html.escape(url_for(root))}">{html.escape(root.name)}</a>']
    for part in path.relative_to(root).parts[:-1]:
        folder = folder / part
        links.append(f'<a href="{html.escape(url_for(folder))}">{html.escape(part)}</a>')
    name = path.name + ("/" if path.is_dir() else "")
    return f'<nav class="snoopdoc-nav">{" / ".join(links)} / {html.escape(name)}</nav>'


def project_root(path: Path) -> Path:
    """Top of the git repo holding ``path``, or its folder when it is not in one."""
    folder = path if path.is_dir() else path.parent
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"],
                             cwd=folder, capture_output=True, text=True, check=True).stdout.strip()
        return Path(top).resolve()
    except (OSError, subprocess.CalledProcessError):
        return folder


def committed(source: Path) -> Optional[str]:
    """``source`` as of the last commit, or None when it is in none."""
    try:
        return subprocess.run(["git", "show", f"HEAD:./{source.name}"], cwd=source.parent, capture_output=True,
                              encoding="utf-8", errors="replace", check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None


def project_files(root: Path) -> Iterator[Path]:
    """List project paths. Let Git apply ignore rules, including in repositories below a plain folder."""
    try:
        listed = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=root, capture_output=True, text=True, check=True,
        ).stdout
        for name in listed.split("\0"):
            if name:
                yield root / name
    except (OSError, subprocess.CalledProcessError):
        for folder, subfolders, files in os.walk(root):
            if folder != str(root) and (".git" in subfolders or ".git" in files):
                subfolders.clear()
                yield from project_files(Path(folder))
                continue
            subfolders[:] = [d for d in subfolders if not d.startswith(".") and d not in SKIP_DIRS]
            for name in files:
                yield Path(folder, name)


def find_markdown(root: Path) -> List[Path]:
    """Markdown files under ``root``, leaving out what .gitignore ignores when ``root`` is in a git repo."""
    # --cached also lists tracked files deleted from the work tree
    return sorted(path.resolve() for path in project_files(root)
                  if path.suffix.lower() in MARKDOWN_SUFFIXES and path.is_file())


def first_heading(body: str) -> str:
    """Plain text of the first heading in a rendered page, or "" when it has none."""
    match = HEADING.search(body)
    return html.unescape(re.sub(r"<[^>]+>", "", match.group(2))).strip() if match else ""


def index_body(root: Path, titles: Dict[Path, str], url_for: Callable[[Path], str], by_date: bool = True) -> str:
    """Nested lists mirroring the folders under ``root``, with files before subfolders.

    ``titles`` maps each Markdown file to its first heading, ``url_for`` gives the link to the page of a file or folder.
    Entries go newest first, a folder counting as new as its newest file, or by name unless ``by_date``.
    """
    tree = {}
    for source in titles:
        node = tree
        for part in source.relative_to(root).parts[:-1]:
            node = node.setdefault(part, {})
        node[source.name] = source
    mtimes = {source: source.stat().st_mtime for source in titles}

    def newest(child):
        return mtimes[child] if isinstance(child, Path) else max(map(newest, child.values()))

    def entries(node, folder):
        key = (lambda name: -newest(node[name])) if by_date else str.lower
        files = sorted((name for name, child in node.items() if isinstance(child, Path)), key=key)
        folders = sorted((name for name, child in node.items() if isinstance(child, dict)), key=key)
        out = ["<ul>"]
        for name in files:
            source = node[name]
            title = f' <span class="snoopdoc-title">{html.escape(titles[source])}</span>' if titles[source] else ""
            out.append(f'<li><a href="{html.escape(url_for(source))}">{html.escape(name)}</a>{title}</li>')
        for name in folders:
            link = f'<a href="{html.escape(url_for(folder / name))}">{html.escape(name)}/</a>'
            out.append(f"<li><details open><summary>{link}</summary>{entries(node[name], folder / name)}</details></li>")
        out.append("</ul>")
        return "\n".join(out)

    count = f"{len(titles)} Markdown file{'s' if len(titles) != 1 else ''}"
    order = ('newest first · <a href="?sort=name">sort by name</a>' if by_date
             else 'by name · <a href="?sort=date">sort by date</a>')
    return f"<h1>{html.escape(root.name)}</h1>\n<p>{count}, {order}</p>\n{entries(tree, root)}"

