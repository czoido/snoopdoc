"""Static, local file references for the live graph."""

import ast
import re
from pathlib import Path
from urllib.parse import unquote

from .render import MARKDOWN_SUFFIXES, markdown_links

# Skip large generated sources, such as bundled JavaScript, during live updates.
MAX_SOURCE_BYTES = 512 * 1024
JS_SUFFIXES = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")
FILE_CALLS = {
    "open", "Path", "read_csv", "read_excel", "read_json", "read_parquet", "read_table",
    "to_csv", "to_excel", "to_json", "to_parquet", "savefig", "loadtxt", "savetxt",
}

# Skip comments and unrelated quoted strings. Only literal, relative module specifiers count.
JS_IMPORT = re.compile(
    r"""//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)"""
    r"""|(?:\b(?:import|export)\b\s*(?:[\w$\{*][\w\s$,{}*]{0,2048}?\bfrom\s*)?"""
    r"""|(?P<call>\b(?:require|import)\s*\(\s*))"""
    r"""(?P<quote>["'])(?P<path>\.\.?/[^"'\r\n]+)(?P=quote)(?(call)\s*\))"""
    r"""|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`"""
)


def _first_file(project: Path, candidates):
    for path in candidates:
        try:
            if path.is_file():
                target = path.resolve()
                if target.is_relative_to(project):
                    return target
        except (OSError, RuntimeError, ValueError):
            continue
    return None


def _module(project: Path, roots, name: str):
    for root in roots:
        base = root.joinpath(*name.split("."))
        match = _first_file(project, (base / "__init__.py", base.with_suffix(".py"),
                                      base / "__init__.pyi", base.with_suffix(".pyi")))
        if match:
            return match
    return None


def _python_files(source: Path, project: Path, data: bytes):
    roots = dict.fromkeys((source.parent, project, project / "src"))
    for node in ast.walk(ast.parse(data)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield _module(project, roots, alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level > len(source.parents):
                continue
            bases = (source.parents[node.level - 1],) if node.level else roots
            if node.module:
                yield _module(project, bases, node.module)
            # "from . import util" and "from pkg import util" can name a submodule.
            for alias in node.names:
                if alias.name != "*":
                    name = f"{node.module}.{alias.name}" if node.module else alias.name
                    yield _module(project, bases, name)
        elif isinstance(node, ast.Call) and node.args:
            function = node.func
            name = function.attr if isinstance(function, ast.Attribute) else getattr(function, "id", None)
            arg = node.args[0]
            if name in FILE_CALLS and isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                path = Path(arg.value)
                if not path.anchor and "://" not in arg.value:
                    yield _first_file(project, (source.parent / path, project / path))


def _javascript_files(source: Path, project: Path, data: bytes):
    for match in JS_IMPORT.finditer(data.decode("utf-8", errors="replace")):
        specifier = match.group("path")
        if not specifier:
            continue
        path = source.parent / unquote(re.split(r"[?#]", specifier, maxsplit=1)[0])
        candidates = [path]
        if not path.suffix:
            candidates.extend(path.with_suffix(suffix) for suffix in JS_SUFFIXES)
            candidates.extend(path / ("index" + suffix) for suffix in JS_SUFFIXES)
        yield _first_file(project, candidates)


def related_files(source: Path, project: Path, body: str = "") -> list[Path]:
    """Collect explicit links, local imports and literal file arguments without running the source."""
    suffix = source.suffix.lower()
    if suffix in MARKDOWN_SUFFIXES:
        return markdown_links(source, body, all_files=True)
    if suffix not in (".py", ".pyi") + JS_SUFFIXES:
        return []
    try:
        with source.open("rb") as stream:
            data = stream.read(MAX_SOURCE_BYTES + 1)
        if len(data) > MAX_SOURCE_BYTES:
            return []
        references = _javascript_files if suffix in JS_SUFFIXES else _python_files
        paths = references(source, project, data)
        return list(dict.fromkeys(path for path in paths if path and path != source))
    except (OSError, SyntaxError, ValueError, RecursionError):
        # A file may disappear or contain incomplete syntax while being edited.
        return []
