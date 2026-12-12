# snoopdoc

[![CI](https://github.com/czoido/snoopdoc/actions/workflows/ci.yml/badge.svg)](https://github.com/czoido/snoopdoc/actions/workflows/ci.yml)

*Drop it like it's .md.*

Coding agents write a lot of Markdown: plans, specs, notes and docs. snoopdoc lets you read it while it is being written. Connect it to Claude Code and every Markdown file the agent writes opens in a browser tab, looking as it would on GitHub. The page updates while the agent keeps editing and highlights what changed, so you can follow the agent's work without reading diffs.

You can also open any Markdown file or folder yourself.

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
- **Watch a live map.** `snoop --live` connects agent sessions to the documents they edit and shows how those documents link to each other.
- **Outline** for long documents, and **light and dark themes**.

## Usage

```sh
snoop README.md      # open a file
snoop                # browse the Markdown in the current folder
snoop docs/          # browse another folder
snoop --recent       # see what changed lately, here and in agent sessions
snoop --live         # follow edits and links in a live map
snoop --live docs/ --hours 6    # start with the last six hours
```

Run `snoop --help` for the other options. The package also installs `snoopdoc` as an alias of `snoop`, in case `snoop` clashes with another command on your system.

## Live map

Run `snoop --live` in a folder, even an empty one. The map follows Markdown saved there in the last hour and edits reported by hooks across projects. Use the time selector to change that window, search by file or agent, or click a session to filter by it. Drag the background to pan and use the wheel or zoom controls to explore.

Arrows follow Markdown links. The map includes directly linked files in the watched folder for context. Dashed lines connect sessions to the files they edited. Larger circles indicate more hook writes, and a pulse marks a new edit. Files detected only by modification time have no agent attribution.

Click a document to read it beside the map and jump to the first pending change where available. Badges count unread hook edits or file versions observed locally in this tab. The reader clears the badge once the pending changes have come into view. Previews from other projects are read-only. Use the open button to view a file in its own project.

For session colors and activity outside the watched folder, use the [Claude Code hook](#claude-code-hook) or the [Codex hook](#codex-hook). To keep everything in one tab, set `SNOOPDOC_HOOK=live` for the hook process. On macOS and Linux, the hook command can be `SNOOPDOC_HOOK=live snoop --hook`. The local cache keeps the last 500 edit events with paths, times, agent labels and hashed session identifiers.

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

The hook opens each file once. Later edits update the tab that is already open, and a tab you close stays closed. It ignores Claude Code's own notes under `~/.claude/projects`, and `SNOOPDOC_HOOK=0` turns it off.

## Codex hook

To track Markdown written with `apply_patch`, add this [PostToolUse hook](https://learn.chatgpt.com/docs/hooks) to `~/.codex/config.toml`. This example uses the single-tab mode on macOS and Linux.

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
