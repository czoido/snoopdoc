"""Non-Markdown previews must treat every file, including its name, as data."""

import json
import sys
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from snoopdoc.preview import MAX_COLUMNS, MAX_ROWS, MAX_TEXT, preview_body


@pytest.mark.parametrize("extension,language", [
    ("py", "python"), ("js", "javascript"), ("ts", "typescript"), ("css", "css"), ("html", "html"),
])
def test_source_is_escaped(tmp_path, extension, language):
    source = tmp_path / f"a&b.{extension}"
    source.write_text("</code><script>alert(1)</script>", encoding="utf-8")
    body = preview_body(source)
    assert f'a&amp;b.{extension}' in body
    assert f'<code class="language-{language}">&lt;/code&gt;&lt;script&gt;' in body
    assert "<script>" not in body


@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["LF", "CRLF"])
def test_csv_preserves_quoted_newlines(tmp_path, newline):
    source = tmp_path / "data.csv"
    source.write_text('name,text\n"A,B","<b>\nline two"\n' + "a,b\n" * MAX_ROWS, encoding="utf-8-sig", newline=newline)
    body = preview_body(source)
    assert "<th>name</th>" in body
    assert f"<td>A,B</td><td>&lt;b&gt;{newline}line two</td>" in body
    assert body.count("<tr>") == MAX_ROWS + 1
    assert "sample" in body


def test_tsv_column_limit(tmp_path):
    source = tmp_path / "data.tsv"
    source.write_text("α\t" * MAX_COLUMNS + "last", encoding="utf-16")
    body = preview_body(source)
    assert body.count("<th>α</th>") == MAX_COLUMNS
    assert "last" not in body


def test_notebook_only_shows_cell_sources(tmp_path):
    source = tmp_path / "notebook.ipynb"
    source.write_text(json.dumps({"cells": [
        {"cell_type": "markdown", "source": ["Hello ", "<b>world</b>"]},
        {"cell_type": "code", "source": "print(2)", "outputs": [{"data": {"text/html": "<script>bad</script>"}}]},
    ]}))
    body = preview_body(source)
    assert "Hello &lt;b&gt;world&lt;/b&gt;" in body
    assert '<code class="language-python">print(2)' in body
    assert "bad" not in body


def test_word_text_and_expansion_limit(tmp_path):
    source = tmp_path / "notes.docx"
    with ZipFile(source, "w") as archive:
        archive.writestr("word/document.xml", '<w:document xmlns:w="urn:word"><w:body><w:p>'
                         '<w:r><w:t>A &amp; </w:t></w:r><w:r><w:t>B</w:t></w:r></w:p></w:body></w:document>')
    assert "<p>A &amp; B</p>" in preview_body(source)
    with ZipFile(source, "w", ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", "<p><t>" + "x" * (4 * MAX_TEXT) + "</t></p>")
    assert "unavailable" in preview_body(source)


def test_workbook_uses_tab_order_and_preserves_blank_columns(tmp_path):
    source = tmp_path / "report.xlsx"
    with ZipFile(source, "w") as archive:
        archive.writestr("xl/workbook.xml", '<workbook xmlns:r="urn:rels"><sheets>'
                         '<sheet name="A &amp; B" r:id="r2"/><sheet name="Other" r:id="r1"/></sheets></workbook>')
        archive.writestr("xl/_rels/workbook.xml.rels", '<Relationships>'
                         '<Relationship Id="r2" Target="/xl/worksheets/sheet2.xml"/></Relationships>')
        archive.writestr("xl/sharedStrings.xml", "<sst><si><t>&lt;label&gt;</t></si></sst>")
        archive.writestr("xl/worksheets/sheet2.xml", '<worksheet><sheetData>'
                         '<row><c r="A1" t="s"><v>0</v></c><c r="C1" t="inlineStr"><is><t>Total</t></is></c></row>'
                         '<row><c r="C2"><f>1+1</f><v>2</v></c></row></sheetData></worksheet>')
    body = preview_body(source)
    assert "<h2>A &amp; B</h2>" in body
    assert "<th>&lt;label&gt;</th><th></th><th>Total</th>" in body
    assert "<td></td><td></td><td>2</td>" in body


def test_metadata_fallbacks(tmp_path, monkeypatch):
    source = tmp_path / "data.bin"
    source.write_bytes(b"\x00binary")
    assert "Binary file" in preview_body(source)
    source.write_bytes(b"a" * (MAX_TEXT + 1))
    assert "1 MiB" in preview_body(source)
    for extension in ("xlsx", "docx", "ipynb"):
        source = tmp_path / f"bad.{extension}"
        source.write_bytes(b"broken")
        assert "unavailable" in preview_body(source)
    monkeypatch.setitem(sys.modules, "pyarrow.parquet", None)
    source = tmp_path / "data.parquet"
    source.write_bytes(b"PAR1")
    assert "PyArrow" in preview_body(source)


def test_parquet_sample_when_installed(tmp_path):
    arrow = pytest.importorskip("pyarrow")
    parquet = pytest.importorskip("pyarrow.parquet")
    source = tmp_path / "table.parquet"
    parquet.write_table(arrow.table({"name": ["<text>", None], "value": [1, 2]}), source)
    body = preview_body(source)
    assert "2 rows · 2 columns" in body
    assert "<td>&lt;text&gt;</td><td>1</td>" in body
    assert "<td></td><td>2</td>" in body
