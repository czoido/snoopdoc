"""Bounded, read-only previews for files shown alongside Markdown in the live reader."""

import csv
import io
import json
import re
import zipfile
import zlib
from collections.abc import Iterable, Iterator, Sequence
from html import escape
from pathlib import Path
from xml.etree import ElementTree as ET


MAX_TEXT = 1024 * 1024
MAX_ARCHIVE = 16 * MAX_TEXT
MAX_ROWS = 100
MAX_COLUMNS = 24
MAX_CELLS = 60
LANGUAGES = {
    ".py": "python", ".pyi": "python", ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript",
    ".cjs": "javascript", ".tex": "latex", ".ts": "typescript", ".tsx": "typescript",
    ".css": "css", ".html": "html", ".htm": "html", ".xml": "xml",
    ".json": "json", ".jsonl": "json", ".yaml": "yaml", ".yml": "yaml", ".toml": "ini", ".ini": "ini",
    ".sh": "bash", ".bash": "bash", ".sql": "sql", ".rs": "rust", ".go": "go", ".java": "java",
    ".c": "c", ".cpp": "cpp", ".rb": "ruby", ".r": "r", ".php": "php", ".cs": "csharp",
}


def _code(text: str, language: str = "") -> str:
    attribute = f' class="language-{language}"' if language else ""
    return f"<pre><code{attribute}>{escape(text)}</code></pre>"


def _table(rows: Iterable[Sequence]) -> str:
    output = []
    truncated = False
    for index, row in enumerate(rows):
        if index > MAX_ROWS:
            truncated = True
            break
        tag = "th" if index == 0 else "td"
        truncated |= len(row) > MAX_COLUMNS
        output.append("<tr>")
        for value in row[:MAX_COLUMNS]:
            text = "" if value is None else str(value)
            if len(text) > 400:
                text = text[:400] + "…"
                truncated = True
            output.append(f"<{tag}>{escape(text)}</{tag}>")
        output.append("</tr>")
    if not output:
        return "<p>Empty table</p>"
    note = '<p class="snoopdoc-meta">Showing a sample of the table.</p>' if truncated else ""
    return note + "<table>" + "".join(output) + "</table>"


def _notebook(text: str) -> str:
    notebook = json.loads(text)
    cells = notebook["cells"]
    if not isinstance(cells, list):
        raise ValueError
    language = notebook.get("metadata", {}).get("language_info", {}).get("name", "python")
    if language not in LANGUAGES.values():
        language = ""
    output = []
    for number, cell in enumerate(cells[:MAX_CELLS], 1):
        source = cell["source"]
        if isinstance(source, list):
            source = "".join(source)
        if not isinstance(source, str):
            raise ValueError
        kind = cell["cell_type"]
        output.append(f"<h3>Cell {number} · {escape(kind)}</h3>")
        output.append(_code(source, language if kind == "code" else ""))
    if len(cells) > MAX_CELLS:
        output.append(f"<p>Showing the first {MAX_CELLS} of {len(cells)} cells.</p>")
    body = "".join(output) or "<p>Empty notebook</p>"
    # JSON escape sequences may have produced unpaired surrogates that HTML cannot encode.
    return body.encode("utf-8", errors="replace").decode("utf-8")


def _xml(archive: zipfile.ZipFile, name: str) -> ET.Element:
    # Bound expanded sizes independently of the size of the zip. Office XML needs no DTDs.
    info = archive.getinfo(name)
    if info.file_size > 4 * MAX_TEXT or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise ValueError
    with archive.open(info) as part:
        data = part.read(4 * MAX_TEXT + 1)
    if len(data) > 4 * MAX_TEXT or b"<!DOCTYPE" in data.replace(b"\0", b""):
        raise ValueError
    return ET.fromstring(data)


def _text(node: ET.Element) -> str:
    return "".join(child.text or "" for child in node.iterfind(".//{*}t"))


def _sheet_rows(sheet: ET.Element, strings: list[str]) -> Iterator[list]:
    for row in sheet.iterfind("{*}sheetData/{*}row"):
        values = []
        for cell in row.iterfind("{*}c"):
            # Missing cells are omitted in the XML. Keep later cells in the correct column.
            ref = re.match(r"[A-Z]{1,3}", cell.get("r", ""))
            if ref:
                column = 0
                for letter in ref[0]:
                    column = 26 * column + ord(letter) - ord("A") + 1
                values.extend([""] * (min(column - 1, MAX_COLUMNS) - len(values)))
            if len(values) >= MAX_COLUMNS:
                values.append("")
                break
            kind = cell.get("t")
            value = cell.findtext("{*}v")
            if kind == "s":
                value = strings[int(value)]
            elif kind == "inlineStr":
                value = _text(cell)
            elif kind == "b":
                value = "TRUE" if value == "1" else "FALSE"
            elif value is None and cell.find("{*}f") is not None:
                value = "=" + cell.findtext("{*}f")
            values.append(value)
        yield values


def _office(data: bytes, suffix: str) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if suffix == ".docx":
            document = _xml(archive, "word/document.xml")
            paragraphs = []
            remaining = MAX_TEXT
            for paragraph in document.iterfind(".//{*}p"):
                text = _text(paragraph)
                if len(paragraphs) >= 500 or len(text) > remaining:
                    paragraphs.append('<p class="snoopdoc-meta">Document preview truncated.</p>')
                    break
                paragraphs.append(f"<p>{escape(text)}</p>")
                remaining -= len(text)
            return "".join(paragraphs) or "<p>Empty document</p>"

        # Workbook order can differ from sheet filenames, especially after reordering tabs.
        first = _xml(archive, "xl/workbook.xml").find("{*}sheets/{*}sheet")
        if first is None:
            return "<p>Empty workbook</p>"
        relation = next((v for k, v in first.items() if k.endswith("}id")), None)
        rels = _xml(archive, "xl/_rels/workbook.xml.rels")
        target = next(item.attrib["Target"] for item in rels if item.get("Id") == relation)
        name = target.lstrip("/") if target.startswith("/") else "xl/" + target
        sheet = _xml(archive, name)
        strings = []
        if "xl/sharedStrings.xml" in archive.namelist():
            strings = [_text(item) for item in _xml(archive, "xl/sharedStrings.xml").iterfind("{*}si")]
        return f'<h2>{escape(first.get("name", "First sheet"))}</h2>' + _table(_sheet_rows(sheet, strings))


def _parquet(data: bytes) -> str:
    try:
        import pyarrow.parquet as pq
    except ImportError:
        return "<p>Parquet previews require PyArrow in the snoopdoc environment.</p>"
    with pq.ParquetFile(io.BytesIO(data), thrift_string_size_limit=MAX_ARCHIVE,
                        thrift_container_size_limit=100_000) as file:
        meta = file.metadata
        summary = f"<p>{meta.num_rows:,} rows · {meta.num_columns:,} columns</p>"
        if sum(meta.row_group(i).total_byte_size for i in range(meta.num_row_groups)) > 4 * MAX_ARCHIVE:
            return summary
        names = file.schema_arrow.names
        batch = next(file.iter_batches(batch_size=MAX_ROWS + 1, columns=names[:MAX_COLUMNS], use_threads=False), None)
        rows = zip(*(column.to_pylist() for column in batch.columns)) if batch is not None else []
        return summary + _table([names, *rows])


def preview_body(source: Path) -> str:
    """Render a file as inert text or a sample table. Never execute notebook outputs or formulas."""
    suffix = source.suffix.lower()
    size = source.stat().st_size
    heading = f'<h1>{escape(source.name)}</h1><p class="snoopdoc-meta">{size:,} bytes</p>'
    limit = MAX_ARCHIVE if suffix in (".xlsx", ".docx", ".parquet") else MAX_TEXT
    if size > limit:
        return heading + f"<p>Preview limited to files up to {limit // MAX_TEXT} MiB.</p>"
    try:
        with source.open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise ValueError
        if suffix in (".docx", ".xlsx"):
            return heading + _office(data, suffix)
        if suffix == ".parquet":
            return heading + _parquet(data)
        text = data.decode("utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
        if re.search(r"[\x00-\x08\x0b\x0e-\x1f]", text):
            return heading + "<p>Binary file</p>"
        if suffix in (".csv", ".tsv"):
            delimiter = "," if suffix == ".csv" else "\t"
            return heading + _table(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True))
        if suffix == ".ipynb":
            return heading + _notebook(text)
        return heading + _code(text, LANGUAGES.get(suffix, ""))
    except UnicodeDecodeError:
        return heading + "<p>Binary file or unsupported text encoding.</p>"
    except (ValueError, LookupError, TypeError, AttributeError, StopIteration, RuntimeError, OverflowError,
            csv.Error, ET.ParseError, zipfile.BadZipFile, zlib.error, OSError, EOFError):
        return heading + "<p>Preview unavailable for this file.</p>"
