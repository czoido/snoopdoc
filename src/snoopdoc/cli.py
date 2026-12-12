"""Render Markdown with cmark-gfm and show it live in the default browser.

Given a folder, or nothing for the current one, it opens an index of the Markdown
files under it. Pages come from a server that runs in the background, one per
project, and reload as their files change. The agent hook (--hook) uses the
same servers to show the Markdown an agent writes.
"""

import argparse
import math
import sys
import webbrowser
from importlib.metadata import version
from pathlib import Path
from urllib.parse import quote

from .formats import extensions
from .hook import run_hook
from .live import LIVE_HOURS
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
    mode.add_argument("--live", action="store_true",
                      help="watch a graph of file edits, agent sessions and references (default: Markdown)")
    mode.add_argument("--hook", action="store_true",
                      help="read a Claude Code or Codex PostToolUse event from stdin")
    parser.add_argument("--hours", type=float, help="look back this many hours (--live: 1, --recent: 24)")
    types = parser.add_mutually_exclusive_group()
    types.add_argument("--include", metavar="EXT,...", help="file extensions for --live, e.g. md,pdf,py")
    types.add_argument("--all", action="store_true", help="show all file types in --live")
    # Lets the servers started in the background exit on their own
    parser.add_argument("--idle-timeout", type=float, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if (args.all or args.include is not None) and not args.live:
        parser.error("--include and --all require --live")
    if args.include is not None:
        try:
            args.include = ",".join(extensions(args.include))
        except ValueError as error:
            parser.error(str(error))

    if args.hook:
        return run_hook()

    target = args.path.resolve()
    if not target.exists():
        parser.error(f"no such file or folder: {args.path}")
    if (args.live or args.recent) and not target.is_dir():
        parser.error(("--live" if args.live else "--recent") + " takes a folder")
    if args.live and args.hours is not None and (not math.isfinite(args.hours) or args.hours <= 0):
        parser.error("--live requires a positive, finite number of hours")
    # A live map can start before the first file exists, including its background --watch process.
    if target.is_dir() and not (args.live or args.recent or args.idle_timeout) and not find_markdown(target):
        parser.error(f"no Markdown files under {args.path}")
    # A single file is served with its whole project, so its links to other files work
    root = target if target.is_dir() else project_root(target)

    if args.watch:
        serve(root, None if args.no_open else target, args.idle_timeout)
        return 0

    url = find_server(root) or start_server(root, IDLE_TIMEOUT)
    if url is None:
        parser.exit(1, "snoop: the viewer did not start\n")
    if args.live or args.recent:
        mode_name = "live" if args.live else "recent"
        hours = args.hours if args.hours is not None else (LIVE_HOURS if args.live else 24)
        url += f"/__snoopdoc/{mode_name}?hours={hours:g}"
        if args.all:
            url += "&all=1"
        elif args.include:
            url += "&include=" + quote(args.include, safe=",")
    else:
        url += url_path(root, target)
    if args.no_open:
        print(url)
    else:
        webbrowser.open(url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
