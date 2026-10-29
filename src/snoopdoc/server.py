"""Live viewer: a local server that renders Markdown on request and reloads pages whose files change."""

import hashlib
import json
import mimetypes
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, quote, unquote, urlsplit
from urllib.request import urlopen

from .render import (MARKDOWN_SUFFIXES, digest, find_markdown, first_heading, index_body, markdown_to_html,
                     nav_bar, page)

POLL_SECONDS = 1
# A page counts as open while it polled within this many seconds
SHOWN_SECONDS = 3
IDLE_CHECK_SECONDS = 30


def state_file(root: Path) -> Path:
    """Where the server for ``root`` leaves its port, for other snoopdoc processes to find it."""
    return Path(tempfile.gettempdir()) / f"snoopdoc-server-{digest(root)}.json"


def find_server(root: Path) -> Optional[str]:
    """Base URL of the live server running for ``root``, or None."""
    try:
        url = f"http://127.0.0.1:{json.loads(state_file(root).read_text())['port']}"
        with urlopen(f"{url}/__snoopdoc/ping", timeout=1) as response:
            if json.load(response)["root"] == str(root):
                return url
    except (OSError, ValueError, KeyError):
        pass
    return None


def start_server(root: Path, theme: str, idle_timeout: float) -> Optional[str]:
    """Start a background server for ``root`` that exits once unused, and return its URL."""
    subprocess.Popen(
        [sys.executable, "-m", "snoopdoc", str(root), "--watch", "--no-open",
         "--theme", theme, "--idle-timeout", str(idle_timeout)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        time.sleep(0.1)
        url = find_server(root)
        if url:
            return url
    return None


def request_open(url: str, path: Path, force: bool) -> None:
    """Ask the server at ``url`` to show ``path`` in the browser (see ``Server.open_page``)."""
    query = f"path={quote(str(path))}" + ("&force=1" if force else "")
    urlopen(f"{url}/__snoopdoc/open?{query}", timeout=2).close()


def stamp(path: Path) -> str:
    try:
        stat = path.stat()
        return f"{stat.st_mtime_ns}-{stat.st_size}"
    except OSError:
        return "missing"


def find_readme(folder: Path) -> Optional[Path]:
    return next((child for child in sorted(folder.iterdir())
                 if child.is_file() and child.stem.lower() == "readme"
                 and child.suffix.lower() in MARKDOWN_SUFFIXES), None)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, root: Path, theme: str, idle_timeout: Optional[float]):
        super().__init__(("127.0.0.1", 0), Handler)
        self.root = root
        self.theme = theme
        self.idle_timeout = idle_timeout
        self.url = f"http://127.0.0.1:{self.server_address[1]}"
        self.lock = threading.Lock()
        self.last_poll = {}  # watched path -> when a page showing it last polled
        self.opened = set()  # paths this server already opened in the browser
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
        relative = path.relative_to(self.root).as_posix()
        if relative == ".":
            return "/"
        return "/" + quote(relative) + ("/" if path.is_dir() else "")

    def version(self, watched: Path) -> str:
        """Changes whenever the page for ``watched``, a file or the index of a folder, would change."""
        if watched.is_dir():
            stamps = "\n".join(f"{source}:{stamp(source)}" for source in find_markdown(watched))
            return hashlib.sha1(stamps.encode()).hexdigest()
        return stamp(watched)

    def open_page(self, path: Path, force: bool = False) -> bool:
        """Show ``path`` in the browser unless a tab shows it already or, without ``force``, it was opened before.

        Opening each page once lets an agent rewrite a file many times without piling up tabs,
        and a tab the user closed stays closed.
        """
        with self.lock:
            shown = time.monotonic() - self.last_poll.get(path, float("-inf")) < SHOWN_SECONDS
            if shown or (path in self.opened and not force):
                return False
            self.opened.add(path)
        webbrowser.open(self.url + self.url_for(path))
        return True

    def live_script(self, watched: Path, version: str) -> str:
        """Script that reloads the page once the server reports a version of ``watched`` other than ``version``."""
        return (
            "<script>\n"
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
            "}\n"
            "</script>"
        )

    def doc_page(self, source: Path) -> str:
        # Take the version before reading, so a write in between still triggers a reload
        version = self.version(source)
        relative = source.relative_to(self.root).as_posix()
        body = markdown_to_html(source.read_text(encoding="utf-8", errors="replace"))
        return page(relative, self.url_for(source.parent), self.theme, body,
                    nav_bar("/", self.root.name, relative), self.live_script(source, version), str(source))

    def index_page(self, folder: Path) -> str:
        version = self.version(folder)
        titles = {source: first_heading(markdown_to_html(source.read_text(encoding="utf-8", errors="replace")))
                  for source in find_markdown(folder)}
        nav = "" if folder == self.root else nav_bar("/", self.root.name, folder.relative_to(self.root).as_posix() + "/")
        return page(folder.name, self.url_for(folder), self.theme, index_body(folder, titles, self.url_for),
                    nav, self.live_script(folder, version))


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
        query = {key: values[0] for key, values in parse_qs(url.query).items()}

        if url.path == "/__snoopdoc/ping":
            return self.send(json.dumps({"root": str(server.root)}), "application/json")
        if url.path in ("/__snoopdoc/version", "/__snoopdoc/open"):
            path = server.inside(Path(query["path"])) if "path" in query else None
            if path is None:
                return self.send_error(HTTPStatus.NOT_FOUND)
            if url.path == "/__snoopdoc/version":
                server.last_poll[path] = time.monotonic()
                return self.send(server.version(path), "text/plain")
            opened = server.open_page(path, force=query.get("force") == "1")
            return self.send(json.dumps({"opened": opened}), "application/json")

        target = server.inside(server.root / unquote(url.path).lstrip("/"))
        if target is None or not target.exists():
            return self.send_error(HTTPStatus.NOT_FOUND)
        if target.is_dir():
            if not url.path.endswith("/"):
                return self.redirect(url.path + "/")
            # A folder shows its README as on GitHub, except the root, which is the viewer's home
            readme = find_readme(target) if target != server.root else None
            return self.send(server.doc_page(readme) if readme else server.index_page(target), "text/html")
        if target.suffix.lower() in MARKDOWN_SUFFIXES:
            return self.send(server.doc_page(target), "text/html")
        return self.send(target.read_bytes(), mimetypes.guess_type(target.name)[0] or "application/octet-stream")

    def send(self, content, content_type: str):
        if isinstance(content, str):
            content, content_type = content.encode("utf-8"), f"{content_type}; charset=utf-8"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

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


def serve(root: Path, theme: str, show: Optional[Path], idle_timeout: Optional[float] = None) -> None:
    """Serve ``root`` until interrupted, or until unused for ``idle_timeout`` seconds, opening ``show`` first."""
    url = find_server(root)
    if url:
        # One server per root: hand the page over to the one already running
        if show:
            request_open(url, show, force=True)
        print(url)
        return

    server = Server(root, theme, idle_timeout)
    state = state_file(root)
    state.write_text(json.dumps({"port": server.server_address[1], "pid": os.getpid()}))
    if idle_timeout:
        threading.Thread(target=stop_when_idle, args=(server,), daemon=True).start()
    # A plain kill should also run the cleanup below
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    if show:
        server.open_page(show, force=True)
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
