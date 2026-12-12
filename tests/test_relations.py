"""Static dependencies in the live graph."""

import pytest

from snoopdoc.relations import MAX_SOURCE_BYTES, related_files
from snoopdoc.render import markdown_links, markdown_to_html


def test_markdown_links_to_other_files_and_images(tmp_path):
    source = tmp_path / "plan.md"
    body = markdown_to_html("""\
[Code](src/plot.py#L3) [Data](data.csv) ![Plot](plot%201.png)
[Web](https://example.org/doc.pdf) [Section](#plot) [Notes](notes.md)
""")
    assert markdown_links(source, body) == [tmp_path / "notes.md"]
    assert related_files(source, tmp_path, body) == [
        tmp_path / "src/plot.py", tmp_path / "data.csv", tmp_path / "plot 1.png", tmp_path / "notes.md",
    ]


def test_python_links_local_dependencies_and_file_calls(tmp_path):
    package = tmp_path / "src" / "report"
    charts = package / "charts"
    charts.mkdir(parents=True)
    source = charts / "plot.py"
    source.write_text("""\
import report.model as model
from .. import settings
from .palette import colors
from . import palette
import matplotlib.pyplot as plt

open("summary.txt")
pd.read_csv("data.csv")
plt.savefig("figure.png")
title = "unrelated.txt"
open(dynamic_path)
open("https://example.org/index.html")
raise RuntimeError("Do not execute the source")
""")
    targets = [package / "model.py", package / "settings.pyi", charts / "palette.py",
               charts / "summary.txt", tmp_path / "data.csv", tmp_path / "figure.png"]
    for path in targets + [charts / "unrelated.txt"]:
        path.touch()
    assert related_files(source, tmp_path) == targets


def test_typescript_local_imports_skip_comments_strings_and_external_files(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    source = project / "index.tsx"
    source.write_text("""\
import { table } from "./table";
export { chart } from './charts';
import "./style.css";
const helpers = require("./helpers.js");
const data = import("./table");
const dynamic = import("./ignored.js" + id);
import "react";
import "../outside.js";
// import "./ignored.js";
/* export * from "./ignored.js"; */
const example = 'import "./ignored.js"';
""")
    (project / "charts").mkdir()
    targets = [project / name for name in ("table.ts", "charts/index.tsx", "style.css", "helpers.js")]
    for path in targets + [project / "ignored.js", tmp_path / "outside.js"]:
        path.touch()
    assert related_files(source, project) == targets


@pytest.mark.parametrize("data", [None, "from . import", 'x = "data.csv"', "import data\n" + " " * MAX_SOURCE_BYTES],
                         ids=["missing", "incomplete", "plain string", "large"])
def test_idle_or_incomplete_sources_return_no_edges(tmp_path, data):
    source = tmp_path / "script.py"
    (tmp_path / "data.csv").touch()
    (tmp_path / "data.py").touch()
    if data is not None:
        source.write_text(data)
    assert related_files(source, tmp_path) == []
