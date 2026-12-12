"""Live viewer: a local server per project that renders Markdown on request and reloads pages whose files change."""

import hashlib
import html
import json
import math
import mimetypes
import os
import re
import secrets
import signal
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import List, Optional
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit
from urllib.request import urlopen

from .formats import DEFAULT_TYPES, extensions, file_group
from .live import LIVE_HOURS, LiveGraph, external_document, live_page
from .preview import preview_body
from .recent import LOG, logged, recent_body, recent_files
from .render import (MARKDOWN_SUFFIXES, committed, digest, find_markdown, first_heading, index_body,
                     markdown_links, markdown_to_html, nav_bar, page, project_root, task_positions)

POLL_SECONDS = 1
# A page counts as open while it polled within this many seconds
SHOWN_SECONDS = 3
IDLE_CHECK_SECONDS = 30
# Servers started in the background exit after this long without an open page
IDLE_TIMEOUT = 600
# Open indexes ask for changes every second, but look for new files only this often
LIST_SECONDS = 5
# The theme picked with the toggle, for the pages of every server
THEME = LOG.with_name("theme")
# The list marker of a task list item and its box, with the character inside the box as group 1
TASK_MARKER = re.compile(rb"(?:[-+*]|\d+[.)])[ \t]+\[([ xX])\]")


def state_file(root: Path) -> Path:
    """Where the server for ``root`` leaves its port, for other snoopdoc processes to find it."""
    return Path(tempfile.gettempdir()) / f"snoopdoc-server-{digest(root)}.json"


def find_server(root: Path) -> Optional[str]:
    """Base URL of the live server running for ``root``, or None."""
    try:
        url = f"http://127.0.0.1:{json.loads(state_file(root).read_text())['port']}"
        with urlopen(f"{url}/__snoopdoc/ping", timeout=1) as response:
            info = json.load(response)
            # A server left running across an upgrade may predate the map routes.
            if info["root"] == str(root) and info.get("liveFiles"):
                return url
    except (OSError, ValueError, KeyError):
        pass
    return None


def start_server(root: Path, idle_timeout: float) -> Optional[str]:
    """Start a background server for ``root`` that exits once unused, and return its URL."""
    subprocess.Popen(
        [sys.executable, "-m", "snoopdoc", str(root), "--watch", "--no-open", "--idle-timeout", str(idle_timeout)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        time.sleep(0.1)
        url = find_server(root)
        if url:
            return url
    return None


def request_open(url: str, path: Path) -> None:
    """Ask the server at ``url`` to show ``path`` in the browser (see ``Server.open_page``)."""
    urlopen(f"{url}/__snoopdoc/open?path={quote(str(path))}", timeout=2).close()


def url_path(root: Path, path: Path) -> str:
    """Where the server for ``root`` shows ``path``, a file or folder inside it."""
    relative = path.relative_to(root).as_posix()
    if relative == ".":
        return "/"
    return "/" + quote(relative) + ("/" if path.is_dir() else "")


def saved_theme() -> str:
    try:
        theme = THEME.read_text().strip()
    except OSError:
        return "auto"
    return theme if theme in ("light", "dark") else "auto"


def stamp(path: Path) -> str:
    try:
        stat = path.stat()
        return f"{stat.st_mtime_ns}-{stat.st_size}"
    except OSError:
        return "missing"


def check_task(source: Path, index: int, checked: bool) -> bool:
    """Tick or clear the box of task list item ``index`` in ``source``, or return False when there is none."""
    data = source.read_bytes()
    positions = task_positions(data.decode("utf-8", errors="replace"))
    if index >= len(positions):
        return False
    line, column = positions[index]
    # Split as cmark-gfm counts lines
    lines = data.splitlines(keepends=True)
    marker = TASK_MARKER.search(lines[line - 1], column - 1)
    if not marker:
        return False
    box = marker.start(1)
    lines[line - 1] = lines[line - 1][:box] + (b"x" if checked else b" ") + lines[line - 1][box + 1:]
    source.write_bytes(b"".join(lines))
    return True


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, root: Path, idle_timeout: Optional[float]):
        super().__init__(("127.0.0.1", 0), Handler)
        self.root = root
        self.idle_timeout = idle_timeout
        self.url = f"http://127.0.0.1:{self.server_address[1]}"
        self.lock = threading.Lock()
        self.last_poll = {}  # watched path -> when a page showing it last polled
        self.opened = set()  # paths this server already opened in the browser
        self.listings = {}  # folder -> (when it was listed, its Markdown files)
        self.titles = {}  # Markdown file -> (its stamp, its first heading)
        self.graph = LiveGraph(root)
        self.last_request = time.monotonic()

    def handle_error(self, request, client_address):
        # A tab closed or reloaded mid-response is routine, not worth a traceback
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)

    def inside(self, path: Path) -> Optional[Path]:
        """``path`` resolved, or None when it falls outside the root."""
        path = path.resolve()
        return path if path == self.root or self.root in path.parents else None

    def url_for(self, path: Path) -> str:
        return url_path(self.root, path)

    def markdown_files(self, folder: Path) -> List[Path]:
        listed, files = self.listings.get(folder, (float("-inf"), []))
        if time.monotonic() - listed > LIST_SECONDS:
            files = find_markdown(folder)
            self.listings[folder] = (time.monotonic(), files)
        return [source for source in files if source.is_file()]

    def title(self, source: Path) -> str:
        """First heading of ``source``, rendered again only when the file changes."""
        key = stamp(source)
        cached = self.titles.get(source)
        if cached is None or cached[0] != key:
            text = source.read_text(encoding="utf-8", errors="replace")
            cached = self.titles[source] = (key, first_heading(markdown_to_html(text)))
        return cached[1]

    def version(self, watched: Path) -> str:
        """Changes whenever the page for ``watched``, a file or the index of a folder, would change."""
        if watched.is_dir():
            stamps = "\n".join(f"{source}:{stamp(source)}" for source in self.markdown_files(watched))
            return hashlib.sha1(stamps.encode()).hexdigest()
        return stamp(watched)

    def open_page(self, path: Path) -> bool:
        """Show ``path`` in the browser unless it was opened before or a tab shows it already.

        Opening each page once lets an agent rewrite a file many times without piling up tabs,
        and a tab the user closed stays closed.
        """
        with self.lock:
            shown = time.monotonic() - self.last_poll.get(path, float("-inf")) < SHOWN_SECONDS
            if shown or path in self.opened:
                return False
            self.opened.add(path)
        webbrowser.open(self.url + self.url_for(path))
        return True

    def live_script(self, watched: Path, version: str, nonce: str) -> str:
        """Script that reloads the page once the server reports a version of ``watched`` other than ``version``,
        and saves the task list boxes ticked in it to the file."""
        return (
            f'<script nonce="{nonce}">\n'
            "// Reload as soon as what this page shows changes on disk\n"
            "{\n"
            f"  const watched = {json.dumps(str(watched))};\n"
            f"  const shown = {json.dumps(version)};\n"
            "  setInterval(async () => {\n"
            "    try {\n"
            '      const response = await fetch("/__snoopdoc/version?path=" + encodeURIComponent(watched));\n'
            "      if (response.ok && (await response.text()) !== shown) location.reload();\n"
            "    } catch {}  // the viewer stopped: keep the page as it is\n"
            f"  }}, {POLL_SECONDS * 1000});\n"
            "\n"
            "  // The server refuses a box when the file changed since this version, and the reload shows the file\n"
            '  document.querySelectorAll(".markdown-body li > input[type=checkbox]:first-child").forEach((box, index) => {\n'
            "    box.disabled = false;\n"
            '    box.addEventListener("change", async () => {\n'
            "      const query = new URLSearchParams({ path: watched, version: shown, index, checked: +box.checked });\n"
            "      try {\n"
            '        await fetch("/__snoopdoc/task?" + query, { method: "POST" });\n'
            "        location.reload();\n"
            "      } catch {\n"
            "        box.checked = !box.checked;\n"
            "      }\n"
            "    });\n"
            "  });\n"
            "}\n"
            "</script>"
        )

    def doc_page(self, source: Path, nonce: str, external: bool = False) -> str:
        # Take the version before reading, so a write in between still triggers a reload
        version = self.version(source)
        relative = source.name if external else source.relative_to(self.root).as_posix()
        text = source.read_text(encoding="utf-8", errors="replace")
        before = committed(source)
        return page(relative, markdown_to_html(text), nav="" if external else nav_bar(self.root, source, self.url_for),
                    live="" if external else self.live_script(source, version, nonce), source=str(source),
                    theme=saved_theme(), nonce=nonce, version=version,
                    committed=markdown_to_html(before) if before not in (None, text) else "")

    def index_page(self, folder: Path, nonce: str, by_date: bool = True) -> str:
        version = self.version(folder)
        titles = {source: self.title(source) for source in self.markdown_files(folder)}
        nav = "" if folder == self.root else nav_bar(self.root, folder, self.url_for)
        return page(folder.name, index_body(folder, titles, self.url_for, by_date), nav=nav,
                    live=self.live_script(folder, version, nonce), source=str(folder), theme=saved_theme(),
                    nonce=nonce)

    def preview_page(self, source: Path, nonce: str) -> str:
        if source.suffix.lower() in MARKDOWN_SUFFIXES:
            return self.doc_page(source, nonce, external=True)
        version = stamp(source)
        media = "/__snoopdoc/live/media/" + digest(source)
        name = html.escape(source.name)
        if source.suffix.lower() == ".pdf":
            body = f'<iframe class="snoopdoc-pdf" title="{name}" src="{media}"></iframe>'
        elif file_group(source) == "Images":
            body = f'<img class="snoopdoc-image" alt="{name}" src="{media}">'
        else:
            body = preview_body(source)
        return page(source.name, body, source=str(source), theme=saved_theme(), nonce=nonce, version=version)

    def recent_page(self, hours: float, nonce: str) -> str:
        def url_for(path):
            # Files outside the root open in the server for their own project
            return self.url_for(path) if self.inside(path) else "/__snoopdoc/show?" + urlencode({"path": str(path)})

        body = recent_body(recent_files(self.root, hours), hours, url_for, self.title)
        return page("Recent Markdown", body, theme=saved_theme(), nonce=nonce)


class Handler(BaseHTTPRequestHandler):
    server: Server

    def log_message(self, format, *args):
        pass  # often runs in the background, nobody reads the log

    def do_GET(self):
        server = self.server
        # Only requests addressed to the loopback by name, so other sites can't get in through DNS rebinding
        if self.headers.get("Host", "").rpartition(":")[0] not in ("127.0.0.1", "localhost"):
            return self.send_error(HTTPStatus.FORBIDDEN)
        # Nor through requests their pages fire at it. Same-site counts too, as other local ports are same-site.
        if self.headers.get("Sec-Fetch-Site", "none") not in ("none", "same-origin"):
            return self.send_error(HTTPStatus.FORBIDDEN)
        server.last_request = time.monotonic()
        url = urlsplit(self.path)
        # Saving a task list box is the only write to the project, and the only POST
        if (self.command == "POST") != (url.path == "/__snoopdoc/task"):
            return self.send_error(HTTPStatus.METHOD_NOT_ALLOWED)
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        # Only the scripts of snoopdoc's own pages run, not those in the Markdown
        nonce = secrets.token_urlsafe(16)
        policy = f"script-src 'nonce-{nonce}' 'strict-dynamic'; object-src 'none'; base-uri 'none'"

        if url.path == "/__snoopdoc/ping":
            return self.send(json.dumps({"root": str(server.root), "live": True, "liveFiles": True}), "application/json")
        if url.path == "/__snoopdoc/theme":
            if query.get("set") not in ("light", "dark"):
                return self.send_error(HTTPStatus.BAD_REQUEST)
            THEME.parent.mkdir(parents=True, exist_ok=True)
            THEME.write_text(query["set"])
            return self.no_content()
        if url.path == "/__snoopdoc/recent":
            return self.send(server.recent_page(float(query.get("hours", 24)), nonce), "text/html", policy)
        if url.path == "/__snoopdoc/live":
            return self.send(live_page(saved_theme(), nonce), "text/html", policy)
        if url.path == "/__snoopdoc/live/data":
            try:
                hours = float(query.get("hours", LIVE_HOURS))
                types = extensions(query["include"]) if "include" in query else DEFAULT_TYPES
                if query.get("all") == "1":
                    types = ()
            except ValueError:
                return self.send_error(HTTPStatus.BAD_REQUEST)
            if not math.isfinite(hours) or hours <= 0:
                return self.send_error(HTTPStatus.BAD_REQUEST)
            graph = server.graph.snapshot(server.graph.discover(LIST_SECONDS), hours, types)
            return self.send(json.dumps(graph), "application/json")
        if url.path.startswith(("/__snoopdoc/live/preview/", "/__snoopdoc/live/media/")):
            source = server.graph.preview_path(url.path.rsplit("/", 1)[-1])
            if source is None:
                return self.send_error(HTTPStatus.NOT_FOUND)
            try:
                if url.path.startswith("/__snoopdoc/live/media/"):
                    return self.send_media(source)
                return self.send(server.preview_page(source, nonce), "text/html", policy)
            except OSError:
                return self.send_error(HTTPStatus.NOT_FOUND)
        if url.path == "/__snoopdoc/show":
            path = external_document(query["id"]) if "id" in query else Path(query.get("path", ""))
            if path is None or path not in logged():
                return self.send_error(HTTPStatus.NOT_FOUND)
            root = project_root(path)
            fragment = ""
            if "id" in query and "link" in query:
                # Only follow actual Markdown links within the logged document's project.
                try:
                    link = urlsplit(query["link"])
                    target = (path.parent / unquote(link.path)).resolve()
                    body = markdown_to_html(path.read_text(encoding="utf-8", errors="replace"))
                except (OSError, ValueError, RuntimeError):
                    return self.send_error(HTTPStatus.NOT_FOUND)
                if root not in target.parents or target not in markdown_links(path, body) or not target.is_file():
                    return self.send_error(HTTPStatus.NOT_FOUND)
                path = target
                fragment = "#" + quote(unquote(link.fragment)) if link.fragment else ""
            other = find_server(root) or start_server(root, IDLE_TIMEOUT)
            if other:
                webbrowser.open(other + url_path(root, path) + fragment)
            return self.no_content()
        if url.path in ("/__snoopdoc/version", "/__snoopdoc/open", "/__snoopdoc/task"):
            path = server.inside(Path(query["path"])) if "path" in query else None
            if path is None:
                return self.send_error(HTTPStatus.NOT_FOUND)
            if url.path == "/__snoopdoc/version":
                server.last_poll[path] = time.monotonic()
                return self.send(server.version(path), "text/plain")
            if url.path == "/__snoopdoc/task":
                saved = (path.suffix.lower() in MARKDOWN_SUFFIXES and server.version(path) == query.get("version")
                         and query.get("index", "").isdigit()
                         and check_task(path, int(query["index"]), query.get("checked") == "1"))
                return self.no_content() if saved else self.send_error(HTTPStatus.CONFLICT)
            return self.send(json.dumps({"opened": server.open_page(path)}), "application/json")

        target = server.inside(server.root / unquote(url.path).lstrip("/"))
        if target is None or not target.exists():
            return self.send_error(HTTPStatus.NOT_FOUND)
        if target.is_dir():
            if not url.path.endswith("/"):
                return self.redirect(url.path + "/")
            return self.send(server.index_page(target, nonce, query.get("sort") != "name"), "text/html", policy)
        if target.suffix.lower() in MARKDOWN_SUFFIXES:
            return self.send(server.doc_page(target, nonce), "text/html", policy)
        # Other files run no scripts either, such as an HTML file a page links to
        return self.send(target.read_bytes(), mimetypes.guess_type(target.name)[0] or "application/octet-stream",
                         "sandbox")

    do_POST = do_GET

    def send_media(self, source: Path):
        """Only images and PDF files are sent in their original format. Stream large files."""
        pdf = source.suffix.lower() == ".pdf"
        if not pdf and file_group(source) != "Images":
            return self.send_error(HTTPStatus.NOT_FOUND)
        with source.open("rb") as stream:
            if pdf:
                if b"%PDF-" not in stream.read(1024):
                    return self.send_error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
                stream.seek(0)
            self.send_response(HTTPStatus.OK)
            media_type = mimetypes.guess_type(source.name)[0] or f"image/{source.suffix[1:].lower()}"
            self.send_header("Content-Type", "application/pdf" if pdf else media_type)
            self.send_header("Content-Length", str(os.fstat(stream.fileno()).st_size))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            if not pdf:
                self.send_header("Content-Security-Policy", "sandbox; default-src 'none'; style-src 'unsafe-inline'")
            self.end_headers()
            shutil.copyfileobj(stream, self.wfile)

    def send(self, content, content_type: str, policy: Optional[str] = None):
        if isinstance(content, str):
            content, content_type = content.encode("utf-8"), f"{content_type}; charset=utf-8"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        if policy:
            self.send_header("Content-Security-Policy", policy)
        self.end_headers()
        self.wfile.write(content)

    def no_content(self):
        self.send_response(HTTPStatus.NO_CONTENT)
        self.end_headers()

    def redirect(self, location: str):
        self.send_response(HTTPStatus.FOUND)
        self.send_header("Location", location)
        self.end_headers()


def stop_when_idle(server: Server) -> None:
    # Open pages poll every second, so the server only goes idle once they are all closed
    while True:
        time.sleep(IDLE_CHECK_SECONDS)
        if time.monotonic() - server.last_request > server.idle_timeout:
            server.shutdown()
            return


def serve(root: Path, show: Optional[Path], idle_timeout: Optional[float] = None) -> None:
    """Serve ``root`` until interrupted, or until unused for ``idle_timeout`` seconds, opening ``show`` first."""
    url = find_server(root)
    if url:
        # One server per root: the page comes from the one already running
        if show:
            webbrowser.open(url + url_path(root, show))
        print(url)
        return

    server = Server(root, idle_timeout)
    state = state_file(root)
    state.write_text(json.dumps({"port": server.server_address[1], "pid": os.getpid()}))
    if idle_timeout:
        threading.Thread(target=stop_when_idle, args=(server,), daemon=True).start()
    # A plain kill should also run the cleanup below
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    if show:
        webbrowser.open(server.url + url_path(root, show))
    # Flushed so whoever reads a redirected stdout gets the URL while the server runs
    print(f"Serving {root} at {server.url}, press Ctrl+C to stop", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        try:
            # Leave the state file alone if another server took over the root meanwhile
            if json.loads(state.read_text())["pid"] == os.getpid():
                state.unlink()
        except (OSError, ValueError, KeyError):
            pass
