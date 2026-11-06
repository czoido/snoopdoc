# snoopdoc

[![CI](https://github.com/czoido/snoopdoc/actions/workflows/ci.yml/badge.svg)](https://github.com/czoido/snoopdoc/actions/workflows/ci.yml)

*Drop it like it's .md.*

`snoop` renders Markdown the way GitHub does and opens it in your browser. Point it at a file or a folder, or hook it into Claude Code: every Markdown file the agent writes pops up in a tab and reloads while the agent keeps editing it.

- GitHub Flavored Markdown through [cmark-gfm](https://github.com/github/cmark-gfm), GitHub's own parser: tables, task lists, footnotes, strikethrough and autolinks. Alerts (`> [!NOTE]` and the rest) look as they do on GitHub, and YAML front matter shows as a table. HTML in the Markdown renders, but its scripts never run.
- Syntax highlighting and Mermaid diagrams, loaded from a CDN only by pages that use them.
- A copy button and the language name on every code block, and a link next to every heading.
- A button at the top of each page that copies the path of its Markdown file, to paste into a prompt or a terminal.
- An "On this page" outline for documents with four sections or more, beside the text in wide windows and under the title in narrow ones.
- A folder becomes an index of its Markdown files that skips what `.gitignore` ignores. Links between files work, and a link to a folder opens its README.
- Light and dark themes. Pages follow the system setting until you pick one with the toggle at the top of any page.

## Install

You need Python 3.10 or newer, a C++17 compiler and CMake. The build backend brings Conan along and compiles cmark-gfm from source, so the first install takes a minute.

From a clone of this repository:

```sh
uv tool install .    # or: pipx install .
```

This installs the `snoop` command, plus `snoopdoc` as an alias in case `snoop` clashes with something on your system.

## Usage

```sh
snoop README.md          # open one file, the page reloads when it changes
snoop                    # index every Markdown file under the current folder
snoop --recent           # Markdown changed here in the last 24 h, plus what agents wrote anywhere
snoop docs/ --watch      # run the server in the foreground until Ctrl+C
```

Pages come from a local server that runs in the background, one per project: the git repository around a file, or the folder you name. It serves the whole project, so links between files work, and it exits 10 minutes after its last page closes. `--no-open` prints the URL of the page instead of opening it.

When a page reloads, the blocks that changed since the tab last showed it light up for a few seconds as they come into view, and a button at the bottom leads to those further down. The first time a tab shows a file, the blocks that changed since the last commit light up instead.

## Claude Code hook

Add this to `~/.claude/settings.json` to see every Markdown file an agent writes, in any project:

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Write|Edit|MultiEdit",
        "hooks": [{ "type": "command", "command": "snoop --hook" }]
      }
    ]
  }
}
```

Use the full path from `which snoop` if Claude Code runs with a minimal `PATH`.

The hook opens each file once, through the same background servers. Later edits reload the tab that is already open, and a tab you close stays closed. The hook skips Claude Code's own notes under `~/.claude/projects`, `SNOOPDOC_HOOK=0` turns it off, and `snoop --recent` lists what it has seen.

## How it is built

The parser is cmark-gfm compiled into a small [nanobind](https://github.com/wjakob/nanobind) extension (`src/core.cpp`), built by [conan-py-build](https://github.com/conan-io/conan-py-build). cmark-gfm has no ConanCenter recipe yet, so this repository ships one in `recipes/`.

The tests in `tests/` need that compiled parser, so they run against a fresh build of the package:

```sh
uv run --reinstall-package snoopdoc --with pytest pytest
```

## Releasing

Set the new version in `pyproject.toml`, commit, then tag and push:

```sh
git tag v0.2.0
git push origin v0.2.0
```

The tag runs `.github/workflows/release.yml`, which builds wheels for Linux, macOS and Windows with [cibuildwheel](https://cibuildwheel.pypa.io/) plus the sdist, tests every wheel, and publishes them to PyPI. Running the workflow by hand from the Actions tab builds everything without publishing.

Publishing uses PyPI's trusted publishing, so it needs a one-time setup on PyPI: add a trusted publisher for this repository with workflow `release.yml` and environment `pypi`, and create that environment in the repository settings.

## License

MIT. The extension statically links cmark-gfm (BSD-2-Clause) and nanobind (BSD-3-Clause).
