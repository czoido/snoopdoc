"""The live map combines recent hook events with the folder watched by this server."""

import json
import threading
import time
from pathlib import Path
from string import Template
from typing import List, Optional

from .formats import DEFAULT_TYPES, GROUPS, excluded, file_group
from .recent import activity
from .relations import related_files
from .render import MARKDOWN_SUFFIXES, digest, first_heading, markdown_to_html, project_files, project_root


LIVE_HOURS = 1
TEMPLATE = Template(Path(__file__).with_name("live.html").read_text(encoding="utf-8"))
SCRIPT = Path(__file__).with_name("live.js").read_text(encoding="utf-8")


def live_page(theme: str, nonce: str) -> str:
    return TEMPLATE.substitute(theme=theme, nonce=nonce, groups=json.dumps(GROUPS), script=SCRIPT)


class LiveGraph:
    """Cache only the metadata needed to draw the graph. The browser keeps its own read position."""

    def __init__(self, root: Path):
        self.root = root
        self.lock = threading.Lock()
        self.metadata = {}
        self.projects = {}
        self.hook_paths = set()
        self.paths = {}
        self.listed = float("-inf")

    def discover(self, interval: float) -> List[Path]:
        """Refresh directory membership less frequently than the activity timestamps."""
        with self.lock:
            if time.monotonic() - self.listed >= interval:
                paths = {digest(path): path for path in project_files(self.root) if not excluded(path)}
                if paths != self.paths:
                    # An unchanged import or file argument may now point to a newly created file.
                    self.metadata.clear()
                    self.projects.clear()
                    self.paths = paths
                self.listed = time.monotonic()
            return list(self.paths.values())

    def preview_path(self, identifier: str) -> Optional[Path]:
        source = self.paths.get(identifier)
        if source is None:
            return external_document(identifier)
        try:
            if self.root in source.parents and source.is_file() and source.resolve() == source:
                return source
        except (OSError, RuntimeError):
            pass
        return None

    def project(self, path: Path) -> Path:
        # A watched folder may contain several separate repositories.
        if path.parent not in self.projects:
            if self.root in path.parents:
                project = self.root
                for folder in path.parents:
                    if folder == self.root or (folder / ".git").exists():
                        project = folder
                        break
            else:
                project = project_root(path)
            self.projects[path.parent] = project
        return self.projects[path.parent]

    def describe(self, path: Path, version: str) -> tuple:
        cached = self.metadata.get(path)
        if cached and cached[0] == version:
            return cached
        body = ""
        if path.suffix.lower() in MARKDOWN_SUFFIXES:
            body = markdown_to_html(path.read_text(encoding="utf-8", errors="replace"))
        info = (version, first_heading(body), related_files(path, self.project(path), body))
        self.metadata[path] = info
        return info

    def snapshot(self, files: List[Path], hours: float, types: tuple[str, ...] = DEFAULT_TYPES) -> dict:
        with self.lock:
            return self._snapshot(files, time.time() - hours * 3600, types)

    def _snapshot(self, files: List[Path], since: float, types: tuple[str, ...]) -> dict:
        def included(path):
            return not types or path.suffix.lower()[1:] in types

        events = {}
        records = activity(since)
        hook_paths = {path for path, *_ in records}
        if hook_paths - self.hook_paths:
            self.metadata.clear()
        self.hook_paths = hook_paths
        for path, timestamp, agent, session in records:
            if included(path) and not excluded(path):
                events.setdefault(path, []).append({"at": timestamp, "agent": agent, "session": session})

        # A link alone never grants access to a file outside the folder. Other projects enter
        # only through the hook, and an old path must not redirect us through a new symlink.
        local = {path for path in files if included(path) and self.root in path.parents}
        active = {}
        for path in local | events.keys():
            try:
                stat = path.stat()
                if path not in events and stat.st_mtime < since:
                    continue
                if path.is_file() and path.resolve() == path:
                    active[path] = stat
            except (OSError, RuntimeError):
                continue

        documents = {}
        links = {}

        def add(path, stat, context):
            version = f"{stat.st_mtime_ns}-{stat.st_size}"
            try:
                _, title, targets = self.describe(path, version)
            except OSError:
                return
            project = self.project(path)
            edits = events.get(path, [])
            documents[path] = {
                "id": digest(path), "name": path.name, "title": title, "project": project.name or str(project),
                "path": path.relative_to(project).as_posix(), "version": version, "context": context,
                "modified": max(stat.st_mtime, edits[0]["at"]) if edits else stat.st_mtime, "edits": edits,
                "external": self.root not in path.parents, "projectId": digest(project), "group": file_group(path),
                "localPath": path.relative_to(self.root).as_posix() if self.root in path.parents else None,
            }
            links[path] = targets

        for path, stat in active.items():
            add(path, stat, False)
        # One hop of context makes a shared specification visible even when nobody edited it.
        targets = {target for paths in links.values() for target in paths}
        for path in (targets & local) - active.keys():
            try:
                if path.is_file() and path.resolve() == path:
                    add(path, path.stat(), True)
            except (OSError, RuntimeError):
                continue
        for path, doc in documents.items():
            doc["links"] = [documents[target]["id"] for target in links[path] if target in documents]
        self.metadata = {path: self.metadata[path] for path in documents}
        self.projects = {path.parent: self.projects[path.parent] for path in documents if path.parent in self.projects}
        return {"folder": self.root.name or str(self.root),
                "documents": sorted(documents.values(), key=lambda doc: (doc["context"], -doc["modified"], doc["id"]))}


def external_document(identifier: str) -> Optional[Path]:
    """Resolve an opaque ID against actual hook records, never a path supplied by a browser."""
    for path, _, _, _ in activity(0):
        if digest(path) != identifier or excluded(path):
            continue
        try:
            if path.is_file() and path.resolve() == path:
                return path
        except (OSError, RuntimeError):
            continue
    return None
