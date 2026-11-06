"""Render Markdown with cmark-gfm and show it live in the default browser.

Given a folder, or nothing for the current one, it opens an index of the Markdown
files under it. Pages come from a server that runs in the background, one per
project, and reload as their files change. The Claude Code hook (--hook) uses the
same servers to show the Markdown an agent writes.
"""

import argparse
import sys
import webbrowser
from importlib.metadata import version
from pathlib import Path

from .hook import run_hook
from .render import find_markdown, project_root
from .server import IDLE_TIMEOUT, find_server, serve, start_server, url_path


def main() -> int:
    parser = argparse.ArgumentParser(prog="snoop", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=f"%(prog)s {version('snoopdoc')}")
    parser.add_argument("path", type=Path, nargs="?", default=Path("."),
                        help="Markdown file to view, or folder to index (default: the current folder)")
    parser.add_argument("--no-open", action="store_true", help="don't open the browser, only print the URL of the page")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--watch", action="store_true",
                      help="run the server in the foreground until Ctrl+C, instead of in the background")
    mode.add_argument("--recent", action="store_true",
                      help="list the Markdown files modified lately under the folder, "
                           "plus those the hook saw an agent write anywhere")
    mode.add_argument("--hook", action="store_true",
                      help="run as a Claude Code PostToolUse hook, reading the event from stdin")
    parser.add_argument("--hours", type=float, default=24, help="how far back --recent looks (default: 24)")
    # Lets the servers started in the background exit on their own
    parser.add_argument("--idle-timeout", type=float, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.hook:
        return run_hook()

    target = args.path.resolve()
    if not target.exists():
        parser.error(f"no such file or folder: {args.path}")
    if args.recent and not target.is_dir():
        parser.error("--recent takes a folder")
    if target.is_dir() and not args.recent and not find_markdown(target):
        parser.error(f"no Markdown files under {args.path}")
    # A single file is served with its whole project, so its links to other files work
    root = target if target.is_dir() else project_root(target)

    if args.watch:
        serve(root, None if args.no_open else target, args.idle_timeout)
        return 0

    url = find_server(root) or start_server(root, IDLE_TIMEOUT)
    if url is None:
        parser.exit(1, "snoop: the viewer did not start\n")
    url += f"/__snoopdoc/recent?hours={args.hours:g}" if args.recent else url_path(root, target)
    if args.no_open:
        print(url)
    else:
        webbrowser.open(url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
