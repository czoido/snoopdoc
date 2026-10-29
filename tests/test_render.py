"""What snoopdoc adds on top of cmark-gfm. They need the compiled parser, see the README for how to run them."""

import pytest

from snoopdoc.render import markdown_to_html, page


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


def test_page_copies_escaped_path():
    # Also fails if a stray $ in the template breaks string.Template
    html = page("t", "file:///docs/", "auto", "<p>b</p>", source="/docs/it's & more.md")
    assert 'data-path="/docs/it&#x27;s &amp; more.md"' in html
    assert "<span>it&#x27;s &amp; more.md</span>" in html


def test_index_page_has_no_path():
    assert 'data-path=""' in page("t", "file:///docs/", "auto", "<p>b</p>")
