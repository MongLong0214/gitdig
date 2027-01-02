"""gitdig: the shared CLI a Codex or Claude Code session calls to search GitHub, read public code at a
fixed revision and check its verdict; gitdig ask does all of it with a model on this computer.
Results on stdout, notes and problems on stderr."""

import argparse
import json
import os
import sys
from importlib.metadata import version

import httpx

from gitdig import ask, follow, install, local, read, saved, verdict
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
    keep = commands.add_parser(
        "save",
        help="check one project from a result and save it for later",
        description="gitdig save OWNER/NAME reads the same JSON as gitdig check on stdin, checks "
        "only that project and saves the result under ~/.gitdig/saved.",
    )
    keep.add_argument("name", metavar="OWNER/NAME")
    reopen = commands.add_parser(
        "saved",
        help="list saved projects, or print one; works offline",
        description="gitdig saved lists saved projects, newest first. gitdig saved OWNER/NAME "
        "prints its entries with their reports. Nothing is fetched.",
    )
    reopen.add_argument("name", nargs="?", metavar="OWNER/NAME")
    reopen.add_argument(
        "--from", dest="first", type=int, default=1, metavar="N", help="start at the Nth"
    )
    remove = commands.add_parser(
        "unsave", help="remove a saved project; --undo brings it back with all its entries"
    )
    remove.add_argument("name", metavar="OWNER/NAME")
    remove.add_argument("--undo", action="store_true", help="bring back what was removed")
    commands.add_parser(
        "follow",
        help="follow a question: check a verdict given as JSON on stdin and keep it",
        description="gitdig follow reads the JSON of gitdig check (must_haves or topic, where the "
        'list of projects may be empty) plus "queries", one to five, and optionally "skipped", '
        "names not worth reading. It is kept under ~/.gitdig/following.",
    )
    latest = commands.add_parser(
        "news",
        help="refresh every followed question and print what changed",
        description="gitdig news searches again and looks each stored quote up in a new release, "
        "then prints unread changes, what to judge and what could not be checked.",
    )
    latest.add_argument("--seen", action="store_true", help="mark the changes printed as read")
    latest.add_argument("--offline", action="store_true", help="print what is kept, no refresh")
    stop = commands.add_parser("unfollow", help="stop following a question; --undo follows again")
    stop.add_argument("number", type=int, metavar="NUMBER")
    stop.add_argument("--undo", action="store_true", help="follow it again")
    commands.add_parser("setup", help="install the gitdig skill for Claude Code and Codex")
    question = commands.add_parser(
        "ask",
        help="answer a need start to finish with a model on this computer, through Ollama",
        description='gitdig ask "NEED" plans, searches, reads and judges with a local model '
        "through Ollama, then checks every quote as gitdig check does. Only search terms and "
        "public reads go to GitHub; nothing else leaves this computer.",
    )
    question.add_argument("need", metavar="NEED", help="what you need, in any language")
    return top


def main(argv: list[str] | None = None, transport: httpx.BaseTransport | None = None) -> int:
    try:
        args = parser().parse_args(argv)
        if args.command == "setup":
            show(install.setup())
            return 0
        # Saved projects are reopened offline: no network client is made for them.
        if args.command == "saved":
            if args.name:
                show(saved.entries(args.name, args.first))
            else:
                show(saved.listing(args.first, say))
            return 0
        if args.command == "unsave":
            show(saved.undo(args.name) if args.undo else saved.unsave(args.name))
            return 0
        if args.command == "unfollow":
            show(follow.unfollow(args.number, args.undo))
            return 0
        if args.command == "news" and (args.seen or args.offline):
            show(follow.seen(say) if args.seen else follow.news(None, say))
            return 0
        data = _stdin(args) if args.command in ("check", "save", "follow") else None
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        headers = {"User-Agent": f"gitdig/{version('gitdig')}"}
        with httpx.Client(
            transport=transport, timeout=30.0, headers=headers, follow_redirects=True
        ) as http:
            if args.command == "ask":
                return _ask(args.need, GitHub(http, token), transport)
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
    if args.command == "save":
        show(saved.save(github, args.name, data, say))
        return 0
    if args.command == "follow":
        show(follow.follow(github, data, say))
        return 0
    if args.command == "news":
        show(follow.news(github, say))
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


def _ask(need: str, github: GitHub, transport: httpx.BaseTransport | None) -> int:
    need = clean(need).strip()
    if not need:
        raise Problem('Say what you need: gitdig ask "live captions with timestamps"')
    with local.Ollama(transport, say) as model:
        model.ready()
        show(ask.answer(need, model.ask, github, say))
    return 0


def _stdin(args: argparse.Namespace) -> object:
    command = {"save": "gitdig save OWNER/NAME", "follow": "gitdig follow"}.get(
        args.command, "gitdig check"
    )
    if sys.stdin.isatty():
        raise Problem(
            f"gitdig {args.command} reads the verdict as JSON on stdin: {command} < verdict.json"
        )
    try:
        return json.loads(sys.stdin.read())
    except json.JSONDecodeError as error:
        raise Problem(
            f"gitdig {args.command} needs JSON on stdin: {error.msg} at line {error.lineno}, "
            f"column {error.colno}."
        ) from None
