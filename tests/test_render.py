"""What snoopdoc adds on top of cmark-gfm."""

import os

import pytest

from snoopdoc.render import index_body, markdown_links, markdown_to_html, nav_bar, page


@pytest.mark.parametrize("markdown, expected", [
    # Top-level keys become rows, and quoted strings lose their quotes
    ('---\nname: x\ndescription: "Use when: y"\n---\n# T\n',
     "<tr><th>name</th><td>x</td></tr>\n<tr><th>description</th><td>Use when: y</td></tr>"),
    # Nested values keep their YAML layout
    ("---\nmetadata:\n  type: project\n---\n", "<td><code>type: project</code></td>"),
    # Folded text reads as one line
    ("---\nsummary: >\n  one\n  two\n---\n", "<td>one two</td>"),
    # Windows line endings and a byte order mark
    ("﻿---\r\ntitle: Hi\r\n---\r\n", "<tr><th>title</th><td>Hi</td></tr>"),
    # Anything but a mapping shows as code
    ("---\n- a\n---\n", '<pre><code class="language-yaml">- a\n</code></pre>'),
])
def test_front_matter(markdown, expected):
    html = markdown_to_html(markdown)
    assert expected in html
    assert "<hr />" not in html


@pytest.mark.parametrize("markdown", [
    "---\ntitle: no closing line\n\n# T\n",
    "# T\n\n---\n\ntext\n",
])
def test_not_front_matter(markdown):
    html = markdown_to_html(markdown)
    assert "snoopdoc-frontmatter" not in html
    assert "<hr />" in html


@pytest.mark.parametrize("markdown", [
    "> [!NOTE]\n> Body\n",
    "> [!note]\n>\n> Body\n",
])
def test_alert(markdown):
    html = markdown_to_html(markdown)
    assert '<blockquote class="snoopdoc-alert snoopdoc-alert-note">' in html
    assert "Note</p>\n<p>Body</p>" in html


@pytest.mark.parametrize("markdown", [
    "> [!NOTE] on the marker's line\n",
    "> [!FOO]\n> Body\n",
])
def test_not_alert(markdown):
    assert "snoopdoc-alert" not in markdown_to_html(markdown)


def test_markdown_links_resolve_and_deduplicate_in_order(tmp_path):
    source = tmp_path / "docs" / "plan.md"
    body = markdown_to_html("""\
[API][ref] [Local](notes.MARKDOWN?view=1#heading) [Same](../API%20guide.md)

[ref]: <../API guide.md#start>

<a href="a&amp;b.md">Raw HTML</a>
""")
    assert markdown_links(source, body) == [
        tmp_path / "API guide.md", source.parent / "notes.MARKDOWN", source.parent / "a&b.md",
    ]


def test_markdown_links_skip_non_documents_and_examples(tmp_path):
    body = markdown_to_html("""\
[Self](./plan.md#intro) [Section](#anchor) [Absolute](/docs/api.md)
[Web](https://example.org/doc.md) [Remote](//example.org/doc.md) [File](file:///doc.md)
[UNC](%5C%5Cexample.org%5Cdoc.md) [Encoded absolute](%2Fdocs%2Fapi.md)
![Image](picture.md) [Other](demo.py) `[Inline](example.md)`

```
[Example](example.md)
```

<pre><a href="code.md">Example</a></pre>
<a href="http://[bad/doc.md">Bad URL</a> <a href="bad%00.md">Bad path</a>
""")
    assert markdown_links(tmp_path / "plan.md", body) == []


def test_page_copies_escaped_path():
    # Also fails if a stray $ in the template breaks string.Template
    html = page("t", "<p>b</p>", source="/docs/it's & more.md")
    assert 'data-path="/docs/it&#x27;s &amp; more.md"' in html
    assert "<span>it&#x27;s &amp; more.md</span>" in html


def test_index_newest_first(tmp_path):
    # A folder sorts by its newest file, after the files beside it
    sources = []
    for name, mtime in [("a.md", 1), ("b.md", 3), ("x/c.md", 2), ("y/d.md", 4)]:
        source = tmp_path / name
        source.parent.mkdir(exist_ok=True)
        source.write_text("")
        os.utime(source, (mtime, mtime))
        sources.append(source)
    assert index_body(tmp_path, dict.fromkeys(sources, ""), lambda source: source.name) == f"""\
<h1>{tmp_path.name}</h1>
<p>4 Markdown files, newest first · <a href="?sort=name">sort by name</a></p>
<ul>
<li><a href="b.md">b.md</a></li>
<li><a href="a.md">a.md</a></li>
<li><details open><summary><a href="y">y/</a></summary><ul>
<li><a href="d.md">d.md</a></li>
</ul></details></li>
<li><details open><summary><a href="x">x/</a></summary><ul>
<li><a href="c.md">c.md</a></li>
</ul></details></li>
</ul>"""


def test_nav_links_each_folder(tmp_path):
    source = tmp_path / "a" / "b" / "c.md"
    source.parent.mkdir(parents=True)
    source.write_text("")
    assert nav_bar(tmp_path, source, lambda path: path.name + "/") == (
        f'<nav class="snoopdoc-nav"><a href="{tmp_path.name}/">{tmp_path.name}</a>'
        ' / <a href="a/">a</a> / <a href="b/">b</a> / c.md</nav>')
