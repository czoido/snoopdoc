"""Render Markdown with cmark-gfm and open it in the default browser.

Given a folder, or nothing for the current one, it renders every Markdown file
under it and opens an index of them. With --watch it serves the pages live and
reloads them as their files change, which is how the Claude Code hook (--hook)
shows the Markdown an agent writes.
"""

import argparse
import sys
import webbrowser
from importlib.metadata import version
from pathlib import Path

from .hook import run_hook
from .recent import render_recent
from .render import THEMES, project_root, render, render_index
from .server import serve


def main() -> int:
    parser = argparse.ArgumentParser(prog="snoop", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=f"%(prog)s {version('snoopdoc')}")
    parser.add_argument("path", type=Path, nargs="?", default=Path("."),
                        help="Markdown file to view, or folder to index (default: the current folder)")
    parser.add_argument("--theme", choices=THEMES, default="auto",
                        help="color theme to start with, 'auto' follows the system setting (default: auto). "
                             "The toggle on each page overrides it")
    parser.add_argument("--no-open", action="store_true",
                        help="don't open the browser, only print the path or URL of the result")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--watch", action="store_true",
                      help="serve the pages live and reload them when their files change")
    mode.add_argument("--recent", action="store_true",
                      help="list the Markdown files modified lately under the folder, "
                           "plus those the hook saw an agent write anywhere")
    mode.add_argument("--hook", action="store_true",
                      help="run as a Claude Code PostToolUse hook, reading the event from stdin")
    parser.add_argument("--hours", type=float, default=24, help="how far back --recent looks (default: 24)")
    # Lets the servers the hook starts exit on their own
    parser.add_argument("--idle-timeout", type=float, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.hook:
        return run_hook(args.theme)

    target = args.path.resolve()
    if not target.exists():
        parser.error(f"no such file or folder: {args.path}")

    if args.watch:
        # A single file is served with its whole project, so its links to other files work
        root = target if target.is_dir() else project_root(target)
        serve(root, args.theme, None if args.no_open else target, args.idle_timeout)
        return 0

    if args.recent:
        if not target.is_dir():
            parser.error("--recent takes a folder")
        output = render_recent(target, args.hours, args.theme)
        if output is None:
            parser.error(f"no Markdown files modified in the last {args.hours:g} h")
    elif target.is_dir():
        output = render_index(target, args.theme)
        if output is None:
            parser.error(f"no Markdown files under {args.path}")
    else:
        try:
            output = render(target, args.theme)
        except UnicodeDecodeError:
            parser.error(f"not a UTF-8 text file: {args.path}")

    if args.no_open:
        print(output)
    else:
        webbrowser.open(output.as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
