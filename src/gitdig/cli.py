"""gitdig: the shared CLI a Codex or Claude Code session calls to search GitHub, read public code at a
fixed revision and check its verdict. Results on stdout, notes and problems on stderr."""

import argparse
import json
import os
import sys
from importlib.metadata import version

import httpx

from gitdig import install, read, verdict
from gitdig.github import GitHub, Problem
from gitdig.verdict import clean


class Parser(argparse.ArgumentParser):
    def error(self, message: str):
        raise Problem(f"{self.format_usage().rstrip()}\n{self.prog}: {message}")


def say(message: str) -> None:
    print(clean(message), file=sys.stderr, flush=True)


def show(text: str) -> None:
    print(clean(text), flush=True)


def parser() -> Parser:
    top = Parser(
        prog="gitdig",
        description="Search GitHub, read public code at a fixed revision and check a verdict.",
    )
    top.add_argument("--version", action="version", version=f"gitdig {version('gitdig')}")
    commands = top.add_subparsers(dest="command", required=True, metavar="COMMAND")
    search = commands.add_parser("search", help="search public repositories, one to five queries")
    search.add_argument("queries", nargs="+", metavar="QUERY", help="one query per argument")
    reader = commands.add_parser(
        "read",
        help="read a repository, or files at a revision",
        description="gitdig read OWNER/NAME prints the record, README and file list. "
        "gitdig read OWNER/NAME@REVISION PATH [PATH ...] prints files at that revision; "
        "PATH:START-END prints some lines and DIR/ lists a directory. --find searches the whole "
        "file, or the paths under DIR/.",
    )
    reader.add_argument("target", metavar="OWNER/NAME[@REVISION]")
    reader.add_argument("paths", nargs="*", metavar="PATH")
    reader.add_argument(
        "--find", metavar="PATTERN", help="print only matching lines (regular expression, any case)"
    )
    commands.add_parser("check", help="check a verdict given as JSON on stdin")
    commands.add_parser("setup", help="install the gitdig skill for Claude Code and Codex")
    return top


def main(argv: list[str] | None = None, transport: httpx.BaseTransport | None = None) -> int:
    try:
        args = parser().parse_args(argv)
        if args.command == "setup":
            show(install.setup())
            return 0
        data = _stdin() if args.command == "check" else None
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        headers = {"User-Agent": f"gitdig/{version('gitdig')}"}
        with httpx.Client(
            transport=transport, timeout=30.0, headers=headers, follow_redirects=True
        ) as http:
            return _run(args, data, GitHub(http, token))
    except KeyboardInterrupt:
        say("Cancelled.")
        return 130
    except Problem as error:
        say(str(error))
        return 1
    except httpx.TimeoutException as error:
        say(f"{error.request.url.host} did not answer in time. Try again in a few minutes.")
        return 1
    except httpx.TransportError as error:
        say(
            f"Could not reach {error.request.url.host}. Check your internet connection and try again."
        )
        return 1


def _run(args: argparse.Namespace, data: object, github: GitHub) -> int:
    if args.command == "search":
        show(read.search(github, args.queries))
        return 0
    if args.command == "check":
        show(verdict.check(github, data, say))
        return 0
    repo, revision = read.target(args.target)
    if revision is None:
        if args.paths or args.find is not None:
            raise Problem(
                f"Files are read at a revision: gitdig read {repo}@REVISION PATH. "
                f"gitdig read {repo} prints the revision."
            )
        show(read.front(github, repo, say))
        return 0
    if not args.paths:
        raise Problem(f"Name what to read at that revision: gitdig read {repo}@{revision} PATH")
    text, printed = read.files(github, repo, revision, args.paths, args.find, say)
    if text:
        show(text)
    return 0 if printed else 1


def _stdin() -> object:
    if sys.stdin.isatty():
        raise Problem(
            "gitdig check reads the verdict as JSON on stdin: gitdig check < verdict.json"
        )
    try:
        return json.loads(sys.stdin.read())
    except json.JSONDecodeError as error:
        raise Problem(
            f"gitdig check needs JSON on stdin: {error.msg} at line {error.lineno}, "
            f"column {error.colno}."
        ) from None
