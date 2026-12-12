# snoopdoc

[![CI](https://github.com/czoido/snoopdoc/actions/workflows/ci.yml/badge.svg)](https://github.com/czoido/snoopdoc/actions/workflows/ci.yml)

*Drop it like it's .md.*

Coding agents write a lot of Markdown: plans, specs, notes and docs. snoopdoc lets you read it while it is being written. Connect it to Claude Code and every Markdown file the agent writes opens in a browser tab, looking as it would on GitHub. The page updates while the agent keeps editing and highlights what changed, so you can follow the agent's work without reading diffs.

You can also open any Markdown file or folder yourself. To follow several agents across projects, [see the live map in action](#live-map).

## Quick start

You need Python 3.10 or newer.

```sh
uv tool install snoopdoc    # or: pipx install snoopdoc
snoop README.md
```

To try it without installing anything: `uvx snoopdoc README.md`.

Then add the [Claude Code hook](#claude-code-hook) to see what your agent writes.

## Features

- **Looks like GitHub.** Tables, task lists, alerts, footnotes, code with syntax highlighting, Mermaid diagrams and front matter display as they do on GitHub.
- **Follow the changes.** The page updates when the file changes and highlights what is new, with a button to reach changes further down. When you first open a file, it highlights what changed since the last commit.
- **Tick tasks from the page.** Checking a box in a task list saves it to the file.
- **Copy the path.** One click copies the path of the file, to paste it into a prompt or a terminal. Code blocks have their own copy button.
- **Browse a folder.** A folder opens as a list of its Markdown documents, newest first or by name, and links between documents work.
- **Find recent work.** `snoop --recent` lists the Markdown changed in the last day, including what agents wrote in other projects.
- **Watch a live map.** `snoop --live` groups files by project and connects agent sessions, source files, data and documents.
- **Outline** for long documents, and **light and dark themes**.

## Usage

```sh
snoop README.md      # open a file
snoop                # browse the Markdown in the current folder
snoop docs/          # browse another folder
snoop --recent       # see what changed lately, here and in agent sessions
snoop --live         # follow edits and links in a live map
snoop --live --include md,pdf,py,csv   # choose extensions
snoop --live --all                     # include all file types
snoop --live ~/projects --hours 6 --all   # watch several repositories under a folder
```

Run `snoop --help` for the other options. The package also installs `snoopdoc` as an alias of `snoop`, in case `snoop` clashes with another command on your system.

## Live map

Run `snoop --live` from any folder, even an empty one. The map starts with Markdown from the last hour. This demo uses `snoop --live --all` with simulated Codex and Claude Code edits in two projects.

![The live map zooms into a project, highlights a Python script's file references and shows a sales report updating beside the map.](https://raw.githubusercontent.com/mrmumei/snoopdoc/644594bc4df899bbccb1ef230f9ab6be0596bbba/snoop-live-0.2.0.gif)

Use **File types** to add PDFs, Python, notebooks, web files, configuration, tables or images. Choose **Only** beside a group to focus on it, or **All files** to include other formats and files without extensions. The URL keeps your time window and filters.

### How files appear

- **From disk.** The map checks modification times under the current folder or a folder you pass. It refreshes the file list every five seconds and groups nested Git repositories separately. Git supplies tracked and unignored files. Elsewhere, snoopdoc skips hidden directories and common build folders. Shell commands and manual edits appear here without an agent name.
- **From agents.** The [Claude Code hook](#claude-code-hook) and [Codex hook](#codex-hook) report direct writes across projects. You can run the map in an empty folder to see just hook activity. Set `SNOOPDOC_HOOK=live snoop --hook` as the hook command on macOS and Linux to keep the work in one tab. Without hooks, snoopdoc only watches the folder you choose.

Hooks record all supported writes regardless of the current view. The local cache keeps the latest 500 events with paths, timestamps, agent names and hashed session IDs. Only Markdown opens automatically and appears in `--recent`. Live discovery and hooks skip symbolic links, dependency folders and common private files such as `.env` and private keys. Choose a folder you are comfortable serving locally.

### Reading the map

Dashed lines connect sessions to files they edited. Arrows point to local Markdown links and images, Python imports and literal paths such as `read_csv("sales.csv")`, and relative JavaScript or TypeScript imports. References are static. The map never runs the source code. Direct references in the watched folder can appear as context outside the time window if they match the file filter.

Click a project name in the file list to center its files and agents on the map. This keeps the other projects in the list. Live updates preserve your zoom. Use **Fit graph** to see all projects again. You can also search by file or agent, click a session to filter by it, drag to pan or use the wheel to zoom.

Click a file to open the reader beside the map. Badges count unread hook edits or file versions observed locally in this tab. The reader clears the badge after showing the changes. Markdown supports change highlighting. Previews from other projects are read-only.

PDFs use the browser viewer. Code, images, notebook sources and Word text open inline. Tables show up to 100 rows and 24 columns, with the first sheet for Excel. Install `uv tool install 'snoopdoc[parquet]'` for Parquet previews. Text previews are limited to 1 MiB and Office and Parquet previews to 16 MiB. Other binary files show basic file information.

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

The hook opens each Markdown file once. Later edits update the tab that is already open, and a tab you close stays closed. It ignores Claude Code's own notes under `~/.claude/projects`, and `SNOOPDOC_HOOK=0` turns it off.

## Codex hook

To track files written with `apply_patch`, add this [PostToolUse hook](https://learn.chatgpt.com/docs/hooks) to `~/.codex/config.toml`. This example uses the single-tab mode on macOS and Linux.

```toml
[[hooks.PostToolUse]]
matcher = "^apply_patch$"

[[hooks.PostToolUse.hooks]]
type = "command"
command = "SNOOPDOC_HOOK=live snoop --hook"
```

Edits made by shell commands in the watched folder still appear as local changes.

## How it works

Pages are rendered with [cmark-gfm](https://github.com/github/cmark-gfm), GitHub's own Markdown parser, through the [cmarkgfm](https://github.com/theacodes/cmarkgfm) bindings.

`snoop` starts a small server in the background, one per project, and opens the page in your default browser. The project is the git repository around the file, or the folder you name. The server serves the whole project, so links between files work, and it exits 10 minutes after its last page closes.

The server listens only on 127.0.0.1 and refuses requests addressed to any other host name. HTML in the Markdown renders, but its scripts never run. Syntax highlighting and Mermaid load from a CDN, only on pages that use them.

## Development

```sh
uv run --with pytest pytest
```

## License

MIT
