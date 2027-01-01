"""gitdig check: the session's verdict, with every quote found in the source before it gets a link.
The session reads and judges; this program fetches the cited files, checks the quotes and decides.
With a device, it also compares each project's published requirements with that computer.
For a field the person explores, the input is a topic and up to five jobs with one project each.
For a tool the person uses, the input is that tool and up to three alternatives to compare."""

import json
import math
import re
import shlex
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import quote

from gitdig import device
from gitdig.github import GitHub, Problem, Unreadable

Say = Callable[[str], None]

FITS, NEEDS_CHECKING, DOES_NOT_FIT = "Fits", "Needs checking", "Does not fit"
DOCUMENTED, NOT_RELEASED = "Fits by its documentation only", "Not released yet"
RANK = {FITS: 0, DOCUMENTED: 1, NOT_RELEASED: 2, NEEDS_CHECKING: 3, DOES_NOT_FIT: 4}
UNRELEASED = "unreleased"
BETTER, NOT_BETTER = "Better", "Not better"
COMPARED = {BETTER: 0, NEEDS_CHECKING: 1, NOT_BETTER: 2}
NAME = re.compile(r"[A-Za-z0-9-]+/[\w.-]+", re.ASCII)
REVISION = re.compile(r"[0-9a-f]{40}")
# A git tag, which may hold / @ +: no space or control character, none of ~^:?*[\, and no path
# part that is empty or starts with a dot, so in a URL it cannot climb out of the repository.
TAG = re.compile(r"(?:(?!\.)[^\x00-\x20\x7f~^:?*\[\\/]+/)*(?!\.)[^\x00-\x20\x7f~^:?*\[\\/]+")
DOCUMENTATION = (".md", ".mdx", ".markdown", ".rst", ".adoc", ".txt")
MATCHES, CONFLICTS = "matches", "conflicts"
SYSTEMS = {"macos": "macOS", "windows": "Windows", "linux": "Linux"}
CHIPS = ("arm64", "x86_64")
GPUS = {"nvidia": "NVIDIA", "apple": "Apple", "amd": "AMD"}
STATED = ("os", "chip", "memory")  # Named as not stated when the requirements leave them out.
PUBLISHED = "Published requirements only: gitdig did not run anything or measure speed."


@dataclass
class Repo:
    name: str
    sha: str
    files: dict[str, str] = field(default_factory=dict)
    unreadable: dict[str, str] = field(default_factory=dict)
    release: "Repo | None" = None  # The same files at the latest release tag, whose name is sha.


@dataclass
class Check:
    must_have: str  # Or, for a requirement, what it needs in words.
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
    requires: list[Check] = field(default_factory=list)


def check(github: GitHub, data: object, say: Say) -> str:
    if isinstance(data, dict) and "topic" in data:
        return explore(github, data, say)[0]
    if isinstance(data, dict) and "current" in data:
        return _compare(github, data, say)
    return judged(github, data, say)[0]


def judged(github: GitHub, data: object, say: Say) -> tuple[str, list[Result]]:
    """The printed result of a must-haves verdict and each project's result, best first."""
    must_haves, answers, named = parse(data)
    # This computer is read only when asked for, and only after the input is accepted.
    facts = device.facts() if named == "this" else dict.fromkeys(DEVICE) | (named or {})
    results = []
    for answer in answers:
        paths = [claim["path"] for claim in answer["checks"] if claim["path"]]
        paths += [requirement["path"] for requirement in answer["requires"]]
        repo = _fetch(github, answer["name"], answer["revision"], paths, answer["release"])
        result = _judge(repo, answer, must_haves, say)
        result.requires = _runs(repo, answer["requires"], facts, named == "this", say)
        results.append(result)
    results.sort(key=_order)
    return _render(results, _header(facts, named == "this") if named else None), results


def _fetch(github: GitHub, name: str, sha: str, paths: list[str], release: str = "") -> Repo:
    """The cited files at the revision and, with a release tag, at that tag too."""
    repo = Repo(name, sha)
    sources = [(repo, sha)]
    if release:
        repo.release = Repo(name, release)
        sources.append((repo.release, f"refs/tags/{release}"))
    for source, ref in sources:
        for path in dict.fromkeys(paths):
            try:
                # Output was cleaned before the session copied from it, so compare cleaned text.
                # Cleaning keeps every newline, so line numbers stay those of the raw file.
                source.files[path] = clean(github.file(name, ref, path))
            except Unreadable as error:
                source.unreadable[path] = str(error)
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
    "release": (
        lambda v: isinstance(v, str) and (v == "" or TAG.fullmatch(v)),
        'the latest release tag that gitdig read printed, or "" if it printed none',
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
    "requires": (
        lambda v: isinstance(v, list) and len(v) <= 6,
        "a list of zero to six requirements",
    ),
}
CHECK = {
    "number": (lambda v: type(v) is int, "a must-have number"),
    "status": (lambda v: v in ("met", "unmet", "unknown"), '"met", "unmet" or "unknown"'),
    "reason": SAYS,
    "path": ANY_TEXT,
    "quote": ANY_TEXT,
}
EXPLORATION = {"topic": SAYS, "jobs": None}
FEWEST = ("zero", "one")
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
    **{key: REPOSITORY[key] for key in ("name", "revision", "release", "kind", "gets", "start")},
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


def _gb(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def _each_once(allowed: tuple[str, ...]) -> Callable[[object], bool]:
    def rule(value: object) -> bool:
        if not isinstance(value, list) or not value:
            return False
        return all(item in allowed for item in value) and len(set(value)) == len(value)

    return rule


VERSION = (
    lambda v: isinstance(v, str) and device.VERSION.fullmatch(v),
    'a version such as "13.4"',
)
DEVICE = {
    "os": (lambda v: v in tuple(SYSTEMS), '"macos", "windows" or "linux"'),
    "version": VERSION,
    "chip": (lambda v: v in CHIPS, '"arm64" or "x86_64"'),
    "memory_gb": (_gb, "a number of GB"),
    "gpu": (lambda v: v in (*GPUS, "none"), '"nvidia", "apple", "amd" or "none"'),
}
REQUIREMENT = {
    "what": (lambda v: v in (*STATED, "gpu", "other"), '"os", "chip", "memory", "gpu" or "other"'),
    "needs": None,
    "path": SAYS,
    "quote": SAYS,
}
NEEDS = {
    "os": (
        lambda v: isinstance(v, dict) and bool(v),
        'an object of systems and their lowest version, "" for any, such as {"macos": "13"}',
    ),
    "chip": (_each_once(CHIPS), 'a list of "arm64", "x86_64" or both'),
    "memory": (_gb, "a number of GB"),
    "gpu": (_each_once(tuple(GPUS)), 'a list of one or more of "nvidia", "apple" and "amd"'),
    "other": SAYS,
}
LOWEST = (lambda v: v == "" or VERSION[0](v), '"" for any version, or the lowest, such as "13"')
SYSTEM_NEEDS = {
    "macos": LOWEST,
    "windows": LOWEST,
    "linux": (lambda v: v == "", '"", since Linux versions differ by distribution'),
}


def parse(data: object, least: int = 1) -> tuple[list[str], list[dict], dict | str | None]:
    """The session's verdict and the device it is for, "this" computer or the facts given, or a
    Problem naming the exact field and what was expected. least is the fewest repositories."""
    named = None
    if isinstance(data, dict) and "device" in data:
        named = _device(data["device"])
        data = {key: value for key, value in data.items() if key != "device"}
    data = _fields(data, "the input", {"must_haves": None, "repositories": None})
    must_haves = data["must_haves"]
    if not isinstance(must_haves, list) or not must_haves:
        raise _refuse("must_haves", must_haves, "a list of one or more must-haves")
    for index, must_have in enumerate(must_haves):
        if not _text(must_have):
            raise _refuse(f"must_haves[{index}]", must_have, SAYS[1])
    answers = data["repositories"]
    if not isinstance(answers, list) or not least <= len(answers) <= 3:
        raise _refuse("repositories", answers, f"a list of {FEWEST[least]} to three repositories")
    parsed = []
    for index, answer in enumerate(answers):
        where = f"repositories[{index}]"
        if isinstance(answer, dict) and "requires" in answer and named is None:
            raise _refuse(
                f"{where}.requires", answer["requires"], 'it only with a top-level "device"'
            )
        optional = ("successor", "requires")
        answer = {"successor": "", "requires": []} | _fields(answer, where, REPOSITORY, optional)
        _requires(answer["requires"], where)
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
    return must_haves, parsed, named


def _device(value: object) -> dict | str:
    if value == "this":
        return value
    if not isinstance(value, dict) or not value:
        raise _refuse("device", value, f'"this" or an object with any of {", ".join(DEVICE)}')
    _fields(value, "device", DEVICE, optional=tuple(DEVICE))
    if "version" in value and "os" not in value:
        raise _refuse("device.version", value["version"], "it only together with device.os")
    return value


def _requires(requires: list, where: str) -> None:
    """Each requirement, with what it needs in the form its what asks for, each what used once
    except other."""
    used: dict[str, int] = {}
    for position, requirement in enumerate(requires):
        at = f"{where}.requires[{position}]"
        what = _fields(requirement, at, REQUIREMENT)["what"]
        first = used.setdefault(what, position)
        if first != position and what != "other":
            raise _refuse(f"{at}.what", what, f'a different one from requires[{first}], or "other"')
        rule, needs = NEEDS[what], requirement["needs"]
        if not rule[0](needs):
            raise _refuse(f"{at}.needs", needs, rule[1])
        if what == "os":
            _fields(needs, f"{at}.needs", SYSTEM_NEEDS, optional=tuple(SYSTEM_NEEDS))


def parse_exploration(data: object, least: int = 1) -> tuple[str, list[dict]]:
    """A topic and its jobs, each job and each project used once, or a Problem like parse's."""
    rule = (
        lambda v: isinstance(v, list) and least <= len(v) <= 5,
        f"a list of {FEWEST[least]} to five jobs",
    )
    data = _fields(data, "the input", EXPLORATION | {"jobs": rule})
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
    where = f"{quote(repo.sha)}/{quote(path)}"
    return f"https://github.com/{repo.name}/blob/{where}{plain}#L{first}-L{last}"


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
        which = f"{repo.name}, must-have {number} ({one_line(must_have)})"
        if not link and status != "unknown":
            status, reason = "unknown", f"{reason} (quote not found in the source)"
            say(f"{which}: {_why(repo, path)}")
        elif status == "met" and not _released(repo, path, claim["quote"]):
            status, reason = UNRELEASED, f"{reason} {_not_in(repo)}"
            say(f"{which}: {_unreleased(repo, path, 'it is unreleased')}")
        checks.append(Check(must_have, status, reason, link, documentation))
    return Result(repo, answer, checks, decide(checks))


def decide(checks: list[Check]) -> str:
    statuses = {check.status for check in checks}
    if "unmet" in statuses:
        return DOES_NOT_FIT
    if "unknown" in statuses:
        return NEEDS_CHECKING
    if UNRELEASED in statuses:
        return NOT_RELEASED
    return DOCUMENTED if all(check.documentation for check in checks) else FITS


def _find(repo: Repo | None, path: str, excerpt: str) -> tuple[int, int] | None:
    text = repo.files.get(path) if repo else None
    return locate(text, clean(excerpt)) if text is not None else None


def _cite(repo: Repo, path: str, excerpt: str) -> tuple[str | None, bool]:
    """The link to the quote and whether documentation says it, or no link if it is not there.
    With a release, a quote the revision does not have is looked up at the release tag."""
    for source in (repo, repo.release):
        if span := _find(source, path, excerpt):
            return _link(source, path, span), path.lower().endswith(DOCUMENTATION)
    return None, False


def _released(repo: Repo, path: str, excerpt: str) -> bool:
    """Whether the latest release has the quote. Without a release there is nothing to compare."""
    return repo.release is None or _find(repo.release, path, excerpt) is not None


def _not_in(repo: Repo) -> str:
    return f"(not in the latest release, {one_line(repo.release.sha)})"


def _unreleased(repo: Repo, path: str, outcome: str) -> str:
    release = repo.release
    missing = release.unreadable.get(path) or f"quote not found in {path} at {release.sha}"
    command = f"gitdig read {shlex.quote(f'{repo.name}@{release.sha}')} {shlex.quote(path)}"
    return (
        f"{missing}, so {outcome}. The release may word it differently: look with "
        f"{command} --find '...' and quote the line from there, or leave it unreleased."
    )


def _why(repo: Repo, path: str, outcome: str = "it is now unknown") -> str:
    if not path:
        return f"no path given, so {outcome}. Give the file and a quote from it."
    if path in repo.unreadable:
        return f"{repo.unreadable[path]}, so {outcome}."
    return (
        f"quote not found in {path}, so {outcome}. Copy it again from "
        f"gitdig read {shlex.quote(f'{repo.name}@{repo.sha}')} {shlex.quote(path)}"
    )


# A device


def _runs(repo: Repo, requires: list[dict], facts: dict, this: bool, say: Say) -> list[Check]:
    """Each published requirement against the device, once its quote is found. This never
    changes the verdict or the order."""
    checks = []
    for requirement in requires:
        needs, path = _needs(requirement), requirement["path"]
        link, documentation = _cite(repo, path, requirement["quote"])
        if not link:
            checks.append(Check(needs, "unknown", "quote not found in the source"))
            say(f"{repo.name}, requirement ({needs}): {_why(repo, path)}")
            continue
        status, reason = _meets(requirement, facts, this)
        checks.append(Check(needs, status, reason, link, documentation))
    return checks


def _needs(requirement: dict) -> str:
    """What the requirement needs in words, from its structured values except for other."""
    what, needs = requirement["what"], requirement["needs"]
    if what == "os":
        systems = [f"{SYSTEMS[name]} {lowest}".strip() for name, lowest in needs.items()]
        return f"Needs {_or(systems)}"
    if what == "chip":
        return f"Needs an {_or(needs)} chip"
    if what == "memory":
        return f"Needs {needs:g} GB of memory"
    if what == "gpu":
        return f"Needs an {_or([GPUS[gpu] for gpu in needs])} GPU"
    return one_line(needs)


def _or(names: list[str]) -> str:
    return f"{', '.join(names[:-1])} or {names[-1]}" if len(names) > 1 else names[0]


def _meets(requirement: dict, facts: dict, this: bool) -> tuple[str, str]:
    """matches, conflicts or unknown, and why when the device and the need do not say it."""
    what, needs, system = requirement["what"], requirement["needs"], facts["os"]

    def unknown(fact: str) -> tuple[str, str]:
        reason = f"gitdig could not read this computer's {fact}" if this else f"{fact} not given"
        return "unknown", reason

    if what == "other":
        return "unknown", "gitdig does not check this"
    if what == "os":
        if system is None:
            return unknown("system")
        if system not in needs:
            return CONFLICTS, ""
        lowest, version = needs[system], facts["version"]
        if not lowest:
            return MATCHES, ""
        if version is None:
            return unknown(f"{SYSTEMS[system]} version")
        later = _at_least(version, lowest)
        if later is None:
            return "unknown", f"{SYSTEMS[system]} version known only as {version}"
        return MATCHES if later else CONFLICTS, ""
    if what == "chip":
        chip = facts["chip"]
        if chip is None:
            return unknown("chip")
        if chip in needs:
            return MATCHES, ""
        if chip == "arm64" and system == "macos":
            return "unknown", "built for Intel; it may run through Rosetta"
        if chip == "arm64" and system == "windows":
            return "unknown", "built for x86_64; Windows on Arm may run it through emulation"
        if chip == "arm64" and system is None:
            return unknown("system")
        return CONFLICTS, ""
    if what == "memory":
        memory = facts["memory_gb"]
        if memory is None:
            return unknown("memory")
        # Total memory as reported can be a little under the nominal size: 15.6 for 16.
        return MATCHES if memory >= needs * 0.9 else CONFLICTS, ""
    gpu = facts["gpu"]
    if gpu is None:
        return unknown("GPU")
    return MATCHES if gpu in needs else CONFLICTS, ""


def _at_least(version: str, lowest: str) -> bool | None:
    """Whether version is lowest or later, part by part as numbers: 9 < 10, 13 <= 13.4. None when
    version is too coarse to tell, as 10 against 10.0.19041."""
    have, need = ([int(part) for part in text.split(".")] for text in (version, lowest))
    if len(have) < len(need) and have == need[: len(have)] and any(need[len(have) :]):
        return None
    width = max(len(have), len(need))
    return have + [0] * (width - len(have)) >= need + [0] * (width - len(need))


def _header(facts: dict, this: bool) -> str:
    system = SYSTEMS.get(facts["os"], "")
    if system and facts["version"]:
        system += f" {facts['version']}"
    chip = facts["chip"] or ""
    if facts["os"] == "macos" and chip:
        chip = {"arm64": "Apple silicon", "x86_64": "Intel"}[chip]
    memory = f"{facts['memory_gb']:g} GB" if facts["memory_gb"] else ""
    gpu = {name: f"{maker} GPU" for name, maker in GPUS.items()} | {"none": "no GPU"}
    gpu = gpu.get(facts["gpu"], "")
    if chip == "Apple silicon" and facts["gpu"] == "apple":
        gpu = ""  # Apple silicon already says it.
    described = ", ".join(part for part in (system, chip, memory, gpu) if part)
    if this:
        return f"Runs on this computer ({described})?" if described else "Runs on this computer?"
    return f"Runs on {described}?" if system else f"Runs on a computer with {described}?"


def _runs_on(result: Result, header: str | None, indent: str) -> list[str]:
    """The device and each requirement against it, then which of os, chip and memory the
    project's requirements leave out."""
    if header is None:
        return []
    lines = [f"{indent}{header}"]
    for check in result.requires:
        note = f" ({check.reason})" if check.reason else ""
        link = f": {check.link}" if check.link else ""
        source = " (documentation says so)" if check.documentation else ""
        lines.append(f"{indent}  {check.status:<9} {check.must_have}{note}{link}{source}")
    stated = {requirement["what"] for requirement in result.answer["requires"]}
    if missing := [what for what in STATED if what not in stated]:
        lines.append(f"{indent}  Not stated in what was read: {', '.join(missing)}")
    return lines


def _order(result: Result) -> tuple:
    unmet = sum(check.status == "unmet" for check in result.checks)
    superseded = bool(result.answer["successor"].strip())
    # Prose must not beat code: a must-have quoted from documentation weighs less.
    prose = sum(check.documentation for check in result.checks)
    return RANK[result.verdict], unmet, superseded, prose


def _also(result: Result, header: str | None) -> list[str]:
    """A repository that is not the best: its verdict, what it gets, every must-have and, with a
    device, its requirements."""
    head = f"  {result.repo.name}: {result.verdict}. {one_line(result.answer['gets'])}"
    return [head, *_claims(result, "    "), *_runs_on(result, header, "    ")]


def _closest(results: list[Result]) -> str | None:
    """When nothing fits: the first project in ranked order that one must-have keeps from fitting."""
    for result in results:
        missing = [check for check in result.checks if check.status != "met"]
        if len(missing) == 1 < len(result.checks):  # Dropping the only must-have leaves no need.
            must_have = one_line(missing[0].must_have)
            return f'Fits without "{must_have}": {result.repo.name}. Not applied; ask first.'
    return None


def _table(results: list[Result]) -> list[str]:
    """One row per must-have and one column per project in ranked order, then the verdicts."""

    def row(cells: list[str]) -> str:
        return "| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |"

    lines = [
        row(["Must-have", *(result.repo.name for result in results)]),
        row(["---"] * (len(results) + 1)),
    ]
    for index, check in enumerate(results[0].checks):
        statuses = [result.checks[index].status for result in results]
        lines.append(row([one_line(check.must_have), *statuses]))
    lines.append(row(["Verdict", *(result.verdict for result in results)]))
    return lines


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


def _render(results: list[Result], header: str | None = None) -> str:
    best, others = results[0], results[1:]
    answer = best.answer
    headline = f"{best.verdict}: {best.repo.name}"
    if best.verdict == DOES_NOT_FIT:
        headline = f"Nothing gitdig read fits. Closest: {best.repo.name}"
    lines = [headline, f"https://github.com/{best.repo.name}", one_line(answer["gets"]), ""]
    if best.verdict == DOES_NOT_FIT and (closest := _closest(results)):
        lines += [closest, ""]
    if others:
        lines += [*_table(results), ""]
    lines += [
        f"Kind: {one_line(answer['kind'])}",
        f"Catch: {one_line(answer['catch'])}",
        f"Start: {one_line(answer['start'])}",
        "",
        "Must-haves:",
        *_claims(best, "  "),
    ]
    if header:
        lines += ["", *_runs_on(best, header, "")]
    if others:
        lines += ["", "Also read:"]
        lines += [line for result in others for line in _also(result, header)]
    if header:
        lines += ["", PUBLISHED]
    return "\n".join(lines)


# A field the person explores


def explore(github: GitHub, data: object, say: Say) -> tuple[str, list[str | None]]:
    """The topic, then each job whose quote is found, numbered in the given order; and each job's
    link, None when its quote was not found."""
    topic, jobs = parse_exploration(data)
    lines, unconfirmed, number, links = [one_line(topic)], [], 0, []
    for job in jobs:
        repo = _fetch(github, job["name"], job["revision"], [job["path"]])
        link, documentation = _cite(repo, job["path"], job["quote"])
        links.append(link)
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
    return "\n".join(lines), links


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
            github,
            alternative["name"],
            alternative["revision"],
            cited(alternative, "alternative"),
            alternative["release"],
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
    """The alternative's verdict and its lines. It is better only when its own source shows the gain,
    and the gain is in its latest release when it has one."""
    repo, verdict, body = repos["alternative"], NEEDS_CHECKING, []
    for key in CLAIMS:
        claim, found, links, released = alternative[key], True, [], True
        for evidence in claim["evidence"]:
            source = repos[evidence["of"]]
            which = f"{source.name}, {key} of {repo.name} ({one_line(claim['says'])})"
            link, documentation = _cite(source, evidence["path"], evidence["quote"])
            if link:
                links.append(f"  {link}{' (documentation says so)' if documentation else ''}")
                judged = key == "gain" and alternative["better"] == "yes"
                if judged and not _released(source, evidence["path"], evidence["quote"]):
                    released = False
                    why = _unreleased(source, evidence["path"], "the gain is unreleased")
                    say(f"{which}: {why}")
                continue
            found = False
            say(f"{which}: {_why(source, evidence['path'], f'the {key} is not confirmed')}")
        confirmed = found and bool(claim["evidence"])
        mark = "" if confirmed else " (not confirmed in the source)"
        if not released:
            mark += f" {_not_in(repo)}"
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
            elif alternative["better"] == "yes" and "alternative" in sides and released:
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
