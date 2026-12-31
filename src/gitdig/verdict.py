"""gitdig check: the session's verdict, with every quote found in the source before it gets a link.
The session reads and judges; this program fetches the cited files, checks the quotes and decides."""

import json
import re
import shlex
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import quote

from gitdig.github import GitHub, Problem, Unreadable

Say = Callable[[str], None]

FITS, NEEDS_CHECKING, DOES_NOT_FIT = "Fits", "Needs checking", "Does not fit"
RANK = {FITS: 0, NEEDS_CHECKING: 1, DOES_NOT_FIT: 2}
NAME = re.compile(r"[A-Za-z0-9-]+/[\w.-]+", re.ASCII)
REVISION = re.compile(r"[0-9a-f]{40}")
DOCUMENTATION = (".md", ".mdx", ".markdown", ".rst", ".adoc", ".txt")


@dataclass
class Repo:
    name: str
    sha: str
    files: dict[str, str] = field(default_factory=dict)
    unreadable: dict[str, str] = field(default_factory=dict)


@dataclass
class Check:
    must_have: str
    status: str
    reason: str
    link: str | None = None
    documentation: bool = False


@dataclass
class Result:
    repo: Repo
    answer: dict
    checks: list[Check]
    verdict: str


def check(github: GitHub, data: object, say: Say) -> str:
    must_haves, answers = parse(data)
    results = []
    for answer in answers:
        repo = Repo(answer["name"], answer["revision"])
        for path in dict.fromkeys(claim["path"] for claim in answer["checks"] if claim["path"]):
            try:
                # Output was cleaned before the session copied from it, so compare cleaned text.
                # Cleaning keeps every newline, so line numbers stay those of the raw file.
                repo.files[path] = clean(github.file(repo.name, repo.sha, path))
            except Unreadable as error:
                repo.unreadable[path] = str(error)
        results.append(_judge(repo, answer, must_haves, say))
    results.sort(key=_order)
    return _render(results)


# Input


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


SAYS = (_text, "a non-empty string")
ANY_TEXT = (lambda value: isinstance(value, str), "a string, empty if there is none")
REPOSITORY = {
    "name": (lambda v: isinstance(v, str) and NAME.fullmatch(v), "OWNER/NAME"),
    "revision": (
        lambda v: isinstance(v, str) and REVISION.fullmatch(v),
        "the full 40-character lowercase revision that gitdig read printed",
    ),
    "kind": (lambda v: v in ("app", "library", "demo"), '"app", "library" or "demo"'),
    "gets": SAYS,
    "catch": SAYS,
    "start": SAYS,
    "successor": ANY_TEXT,
    "checks": (lambda v: isinstance(v, list), "a list of checks"),
}
CHECK = {
    "number": (lambda v: type(v) is int, "a must-have number"),
    "status": (lambda v: v in ("met", "unmet", "unknown"), '"met", "unmet" or "unknown"'),
    "reason": SAYS,
    "path": ANY_TEXT,
    "quote": ANY_TEXT,
}


def parse(data: object) -> tuple[list[str], list[dict]]:
    """The session's verdict, or a Problem naming the exact field and what was expected."""
    data = _fields(data, "the input", {"must_haves": None, "repositories": None})
    must_haves = data["must_haves"]
    if not isinstance(must_haves, list) or not must_haves:
        raise _refuse("must_haves", must_haves, "a list of one or more must-haves")
    for index, must_have in enumerate(must_haves):
        if not _text(must_have):
            raise _refuse(f"must_haves[{index}]", must_have, SAYS[1])
    answers = data["repositories"]
    if not isinstance(answers, list) or not 1 <= len(answers) <= 3:
        raise _refuse("repositories", answers, "a list of one to three repositories")
    parsed = []
    for index, answer in enumerate(answers):
        where = f"repositories[{index}]"
        answer = {"successor": ""} | _fields(answer, where, REPOSITORY, optional=("successor",))
        numbers: set[int] = set()
        for position, claim in enumerate(answer["checks"]):
            at = f"{where}.checks[{position}]"
            _fields(claim, at, CHECK)
            number = claim["number"]
            if not 1 <= number <= len(must_haves) or number in numbers:
                raise _refuse(
                    f"{at}.number",
                    number,
                    f"a must-have number from 1 to {len(must_haves)}, each used once",
                )
            numbers.add(number)
        parsed.append(answer)
    return must_haves, parsed


def _fields(value: object, where: str, spec: dict, optional: tuple[str, ...] = ()) -> dict:
    if not isinstance(value, dict):
        raise _refuse(where, value, f"an object with {', '.join(spec)}")
    for key in value:
        if key not in spec:
            raise Problem(
                f"gitdig check refused the input: {_join(where, key)} is not a field; "
                f"expected only {', '.join(spec)}."
            )
    for key, rule in spec.items():
        if key not in value:
            if key in optional:
                continue
            raise Problem(f"gitdig check refused the input: {_join(where, key)} is missing.")
        if rule and not rule[0](value[key]):
            raise _refuse(_join(where, key), value[key], rule[1])
    return value


def _join(where: str, key: str) -> str:
    return key if where == "the input" else f"{where}.{key}"


def _refuse(where: str, value: object, expected: str) -> Problem:
    shown = json.dumps(value, ensure_ascii=False)
    if len(shown) > 80:
        shown = shown[:77] + "..."
    return Problem(f"gitdig check refused the input: {where} is {shown}; expected {expected}.")


# Verdict


def locate(text: str, excerpt: str) -> tuple[int, int] | None:
    """First and last line of the excerpt in the text, ignoring all whitespace."""
    chars, lines, line = [], [], 1
    for char in text:
        if char == "\n":
            line += 1
        elif not char.isspace():
            chars.append(char)
            lines.append(line)
    needle = "".join(excerpt.split())
    start = "".join(chars).find(needle) if needle else -1
    if start < 0:
        return None
    return lines[start], lines[start + len(needle) - 1]


def _link(repo: Repo, path: str, span: tuple[int, int]) -> str:
    # GitHub renders these formats, and a line anchor only works in the plain view.
    plain = "?plain=1" if path.lower().endswith((".md", ".markdown", ".rst", ".adoc")) else ""
    first, last = span
    return f"https://github.com/{repo.name}/blob/{repo.sha}/{quote(path)}{plain}#L{first}-L{last}"


def _judge(repo: Repo, answer: dict, must_haves: list[str], say: Say) -> Result:
    by_number = {claim["number"]: claim for claim in answer["checks"]}
    checks = []
    for number, must_have in enumerate(must_haves, 1):
        claim = by_number.get(number)
        if claim is None:
            checks.append(Check(must_have, "unknown", "Not checked."))
            continue
        path, status, reason = claim["path"], claim["status"], claim["reason"]
        text = repo.files.get(path)
        span = locate(text, clean(claim["quote"])) if text is not None else None
        link = None
        if span:
            link = _link(repo, path, span)
        elif status != "unknown":
            status, reason = "unknown", f"{reason} (quote not found in the source)"
            say(f"{repo.name}, must-have {number} ({one_line(must_have)}): {_why(repo, path)}")
        documentation = bool(span) and path.lower().endswith(DOCUMENTATION)
        checks.append(Check(must_have, status, reason, link, documentation))
    statuses = {check.status for check in checks}
    if "unmet" in statuses:
        verdict = DOES_NOT_FIT
    elif "unknown" in statuses:
        verdict = NEEDS_CHECKING
    else:
        verdict = FITS
    return Result(repo, answer, checks, verdict)


def _why(repo: Repo, path: str) -> str:
    if not path:
        return "no path given, so it is now unknown. Give the file and a quote from it."
    if path in repo.unreadable:
        return f"{repo.unreadable[path]}, so it is now unknown."
    return (
        f"quote not found in {path}, so it is now unknown. Copy it again from "
        f"gitdig read {repo.name}@{repo.sha} {shlex.quote(path)}"
    )


def _order(result: Result) -> tuple:
    unmet = sum(check.status == "unmet" for check in result.checks)
    return RANK[result.verdict], unmet, bool(result.answer["successor"].strip())


def _also(result: Result) -> list[str]:
    """One line on a repository that is not the best, and the link that settles it if it has one."""
    head = f"  {result.repo.name}: {result.verdict}. "
    decisive = {DOES_NOT_FIT: "unmet", NEEDS_CHECKING: "unknown"}.get(result.verdict)
    for check in result.checks:
        if check.status == decisive:
            line = head + _claim(check)
            return [line, f"           {check.link}"] if check.link else [line]
    return [head + one_line(result.answer["gets"])]


def _claim(check: Check) -> str:
    source = " (documentation says so)" if check.documentation else ""
    return f"{one_line(check.must_have)}: {one_line(check.reason)}{source}"


def _render(results: list[Result]) -> str:
    best, others = results[0], results[1:]
    answer = best.answer
    headline = f"{best.verdict}: {best.repo.name}"
    if best.verdict == DOES_NOT_FIT:
        headline = f"Nothing gitdig read fits. Closest: {best.repo.name}"
    lines = [
        headline,
        f"https://github.com/{best.repo.name}",
        one_line(answer["gets"]),
        "",
        f"Kind: {one_line(answer['kind'])}",
        f"Catch: {one_line(answer['catch'])}",
        f"Start: {one_line(answer['start'])}",
        "",
        "Must-haves:",
    ]
    for check in best.checks:
        lines.append(f"  {check.status:<8} {_claim(check)}")
        if check.link:
            lines.append(f"           {check.link}")
    if others:
        lines += ["", "Also read:"]
        lines += [line for result in others for line in _also(result)]
    return "\n".join(lines)


def clean(text: str) -> str:
    """Remove control, escape and invisible formatting characters; keep newlines and tabs."""
    return "".join(c for c in text if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf"))


def one_line(text: str) -> str:
    return " ".join(clean(text).split())
