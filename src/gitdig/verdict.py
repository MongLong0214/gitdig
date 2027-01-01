"""gitdig check: the session's verdict, with every quote found in the source before it gets a link.
The session reads and judges; this program fetches the cited files, checks the quotes and decides.
For a field the person explores, the input is a topic and up to five jobs with one project each.
For a tool the person uses, the input is that tool and up to three alternatives to compare."""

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
BETTER, NOT_BETTER = "Better", "Not better"
COMPARED = {BETTER: 0, NEEDS_CHECKING: 1, NOT_BETTER: 2}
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
    if isinstance(data, dict) and "topic" in data:
        return _explore(github, data, say)
    if isinstance(data, dict) and "current" in data:
        return _compare(github, data, say)
    must_haves, answers = parse(data)
    results = []
    for answer in answers:
        paths = [claim["path"] for claim in answer["checks"] if claim["path"]]
        repo = _fetch(github, answer["name"], answer["revision"], paths)
        results.append(_judge(repo, answer, must_haves, say))
    results.sort(key=_order)
    return _render(results)


def _fetch(github: GitHub, name: str, sha: str, paths: list[str]) -> Repo:
    repo = Repo(name, sha)
    for path in dict.fromkeys(paths):
        try:
            # Output was cleaned before the session copied from it, so compare cleaned text.
            # Cleaning keeps every newline, so line numbers stay those of the raw file.
            repo.files[path] = clean(github.file(name, sha, path))
        except Unreadable as error:
            repo.unreadable[path] = str(error)
    return repo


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
    "kind": (
        lambda v: v in ("app", "library", "resource", "demo"),
        '"app", "library", "resource" or "demo"',
    ),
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
EXPLORATION = {
    "topic": SAYS,
    "jobs": (lambda v: isinstance(v, list) and 1 <= len(v) <= 5, "a list of one to five jobs"),
}
JOB = {
    "job": SAYS,
    **{key: REPOSITORY[key] for key in ("name", "revision", "kind", "gets", "catch")},
    "path": SAYS,
    "quote": SAYS,
}
CLAIMS = ("gain", "loss", "blocker")
COMPARISON = {
    "current": None,
    "reason": SAYS,
    "alternatives": (
        lambda v: isinstance(v, list) and 1 <= len(v) <= 3,
        "a list of one to three alternatives",
    ),
}
CURRENT = {key: REPOSITORY[key] for key in ("name", "revision", "kind", "gets")}
ALTERNATIVE = {
    **{key: REPOSITORY[key] for key in ("name", "revision", "kind", "gets", "start")},
    "better": (lambda v: v in ("yes", "no", "unknown"), '"yes", "no" or "unknown"'),
    **dict.fromkeys(CLAIMS),
}
CLAIM = {
    "says": SAYS,
    "evidence": (lambda v: isinstance(v, list) and len(v) <= 2, "a list of zero to two quotes"),
}
EVIDENCE = {
    "of": (lambda v: v in ("current", "alternative"), '"current" or "alternative"'),
    "path": SAYS,
    "quote": SAYS,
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


def parse_exploration(data: object) -> tuple[str, list[dict]]:
    """A topic and its jobs, each job and each project used once, or a Problem like parse's."""
    data = _fields(data, "the input", EXPLORATION)
    jobs: dict[str, int] = {}
    names: dict[str, int] = {}
    for index, job in enumerate(data["jobs"]):
        where = f"jobs[{index}]"
        _fields(job, where, JOB)
        first = jobs.setdefault("".join(clean(job["job"]).split()).casefold(), index)
        if first != index:
            raise _refuse(f"{where}.job", job["job"], f"a different job from jobs[{first}]")
        first = names.setdefault(job["name"].lower(), index)
        if first != index:
            raise _refuse(f"{where}.name", job["name"], f"a different project from jobs[{first}]")
    return data["topic"], data["jobs"]


def parse_comparison(data: object) -> tuple[str, dict, list[dict]]:
    """The tool in use and its alternatives, each project used once, or a Problem like parse's."""
    data = _fields(data, "the input", COMPARISON)
    current = _fields(data["current"], "current", CURRENT)
    names = {current["name"].lower(): "current"}
    for index, alternative in enumerate(data["alternatives"]):
        where = f"alternatives[{index}]"
        _fields(alternative, where, ALTERNATIVE)
        for key in CLAIMS:
            _fields(alternative[key], f"{where}.{key}", CLAIM)
            for position, evidence in enumerate(alternative[key]["evidence"]):
                _fields(evidence, f"{where}.{key}.evidence[{position}]", EVIDENCE)
        first = names.setdefault(alternative["name"].lower(), where)
        if first != where:
            raise _refuse(f"{where}.name", alternative["name"], f"a different project from {first}")
    return data["reason"], current, data["alternatives"]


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
        link, documentation = _cite(repo, path, claim["quote"])
        if not link and status != "unknown":
            status, reason = "unknown", f"{reason} (quote not found in the source)"
            say(f"{repo.name}, must-have {number} ({one_line(must_have)}): {_why(repo, path)}")
        checks.append(Check(must_have, status, reason, link, documentation))
    statuses = {check.status for check in checks}
    if "unmet" in statuses:
        verdict = DOES_NOT_FIT
    elif "unknown" in statuses:
        verdict = NEEDS_CHECKING
    else:
        verdict = FITS
    return Result(repo, answer, checks, verdict)


def _cite(repo: Repo, path: str, excerpt: str) -> tuple[str | None, bool]:
    """The link to the quote and whether documentation says it, or no link if it is not there."""
    text = repo.files.get(path)
    span = locate(text, clean(excerpt)) if text is not None else None
    if not span:
        return None, False
    return _link(repo, path, span), path.lower().endswith(DOCUMENTATION)


def _why(repo: Repo, path: str, outcome: str = "it is now unknown") -> str:
    if not path:
        return f"no path given, so {outcome}. Give the file and a quote from it."
    if path in repo.unreadable:
        return f"{repo.unreadable[path]}, so {outcome}."
    return (
        f"quote not found in {path}, so {outcome}. Copy it again from "
        f"gitdig read {repo.name}@{repo.sha} {shlex.quote(path)}"
    )


def _order(result: Result) -> tuple:
    unmet = sum(check.status == "unmet" for check in result.checks)
    return RANK[result.verdict], unmet, bool(result.answer["successor"].strip())


def _also(result: Result) -> list[str]:
    """A repository that is not the best: what settles it, or every must-have when it fits too."""
    head = f"  {result.repo.name}: {result.verdict}. "
    if result.verdict == FITS:
        return [head + one_line(result.answer["gets"]), *_claims(result, "    ")]
    decisive = {DOES_NOT_FIT: "unmet", NEEDS_CHECKING: "unknown"}.get(result.verdict)
    for check in result.checks:
        if check.status == decisive:
            line = head + _claim(check)
            return [line, f"           {check.link}"] if check.link else [line]
    return [head + one_line(result.answer["gets"])]


def _claims(result: Result, indent: str) -> list[str]:
    lines = []
    for check in result.checks:
        lines.append(f"{indent}{check.status:<8} {_claim(check)}")
        if check.link:
            lines.append(f"{indent}{'':<8} {check.link}")
    return lines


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
        *_claims(best, "  "),
    ]
    if others:
        lines += ["", "Also read:"]
        lines += [line for result in others for line in _also(result)]
    return "\n".join(lines)


# A field the person explores


def _explore(github: GitHub, data: object, say: Say) -> str:
    """The topic, then each job whose quote is found, numbered in the given order."""
    topic, jobs = parse_exploration(data)
    lines, unconfirmed, number = [one_line(topic)], [], 0
    for job in jobs:
        repo = _fetch(github, job["name"], job["revision"], [job["path"]])
        link, documentation = _cite(repo, job["path"], job["quote"])
        if not link:
            unconfirmed.append(f"  {one_line(job['job'])}: {repo.name}")
            why = _why(repo, job["path"], "it is not recommended")
            say(f"{repo.name} ({one_line(job['job'])}): {why}")
            continue
        number += 1
        source = " (documentation says so)" if documentation else ""
        lines += [
            "",
            f"{number}. {one_line(job['job'])}",
            f"   {repo.name} ({job['kind']}): {one_line(job['gets'])}",
            f"   Catch: {one_line(job['catch'])}",
            f"   {link}{source}",
        ]
    if not number:
        lines += ["", "No project was confirmed in the source."]
    if unconfirmed:
        lines += ["", "Not confirmed in the source, so not recommended:", *unconfirmed]
    return "\n".join(lines)


# A tool the person uses, compared with alternatives


def _compare(github: GitHub, data: object, say: Say) -> str:
    """The tool in use as the baseline, then each alternative, decided by its confirmed gain."""
    reason, current, alternatives = parse_comparison(data)

    def cited(alternative: dict, side: str) -> list[str]:
        claims = [alternative[key] for key in CLAIMS]
        return [e["path"] for claim in claims for e in claim["evidence"] if e["of"] == side]

    paths = [path for alternative in alternatives for path in cited(alternative, "current")]
    base = _fetch(github, current["name"], current["revision"], paths)
    weighed = []
    for alternative in alternatives:
        repo = _fetch(
            github, alternative["name"], alternative["revision"], cited(alternative, "alternative")
        )
        weighed.append(_weigh({"current": base, "alternative": repo}, alternative, say))
    verdicts = [verdict for verdict, _ in weighed]
    if BETTER in verdicts:
        best = alternatives[verdicts.index(BETTER)]["name"]
        headline = f"Better for this than {base.name}: {best}"
    elif set(verdicts) == {NOT_BETTER}:
        headline = f"Keep {base.name}: nothing gitdig read is better for this."
    else:
        headline = f"Not enough evidence to switch from {base.name}."
    lines = [
        headline,
        f"Reason: {one_line(reason)}",
        f"You use: {base.name} ({current['kind']}): {one_line(current['gets'])}",
    ]
    for _, block in sorted(weighed, key=lambda pair: COMPARED[pair[0]]):
        lines += block
    return "\n".join(lines)


def _weigh(repos: dict[str, Repo], alternative: dict, say: Say) -> tuple[str, list[str]]:
    """The alternative's verdict and its lines. It is better only when its own source shows the gain."""
    repo, verdict, body = repos["alternative"], NEEDS_CHECKING, []
    for key in CLAIMS:
        claim, found, links = alternative[key], True, []
        for evidence in claim["evidence"]:
            source = repos[evidence["of"]]
            link, documentation = _cite(source, evidence["path"], evidence["quote"])
            if link:
                links.append(f"  {link}{' (documentation says so)' if documentation else ''}")
                continue
            found = False
            why = _why(source, evidence["path"], f"the {key} is not confirmed")
            say(f"{source.name}, {key} of {repo.name} ({one_line(claim['says'])}): {why}")
        confirmed = found and bool(claim["evidence"])
        mark = "" if confirmed else " (not confirmed in the source)"
        label = "Why" if key == "gain" and alternative["better"] != "yes" else key.capitalize()
        body += [f"{label}: {one_line(claim['says'])}{mark}", *links]
        if key == "gain" and confirmed:
            sides = {evidence["of"] for evidence in claim["evidence"]}
            if "current" not in sides:
                body.append(
                    f"  Not shown in the source of {repos['current'].name}: how it compares."
                )
            if (
                alternative["better"] == "no"
            ):  # The tool in use may already do it: one side is enough.
                verdict = NOT_BETTER
            elif alternative["better"] == "yes" and "alternative" in sides:
                verdict = BETTER
    return verdict, [
        "",
        f"{repo.name} ({alternative['kind']}): {verdict}. {one_line(alternative['gets'])}",
        f"https://github.com/{repo.name}",
        *body,
        f"Start: {one_line(alternative['start'])}",
    ]


def clean(text: str) -> str:
    """Remove control, escape and invisible formatting characters; keep newlines and tabs."""
    return "".join(c for c in text if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf"))


def one_line(text: str) -> str:
    return " ".join(clean(text).split())
