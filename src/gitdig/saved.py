"""gitdig save, saved and unsave: a project kept from a checked result, to reopen later offline.
Each project is one readable JSON file under ~/.gitdig/saved, so sessions saving different projects
never write the same file. A removed project moves to ~/.gitdig/removed until it is brought back."""

import contextlib
import json
import os
import re
import tempfile
from datetime import date
from pathlib import Path

from gitdig import verdict
from gitdig.github import GitHub, Problem
from gitdig.read import BUDGET
from gitdig.verdict import NAME, REVISION, TAG, Say, clean, one_line

DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
ENTRY = {
    "date": lambda v: isinstance(v, str) and DATE.fullmatch(v),
    "why": lambda v: isinstance(v, str) and bool(v.strip()),
    "revision": lambda v: isinstance(v, str) and REVISION.fullmatch(v),
    "release": lambda v: isinstance(v, str) and (v == "" or TAG.fullmatch(v)),
    "report": lambda v: isinstance(v, str),
    "input": lambda v: isinstance(v, dict),
}
HOW = "gitdig save OWNER/NAME < verdict.json, with the same JSON that gitdig check read"


class Damaged(Exception):
    """A file gitdig did not write or cannot read. It is never changed or deleted."""


def today() -> str:
    return date.today().isoformat()


def save(github: GitHub, name: str, data: object, say: Say) -> str:
    """Check the input reduced to that one project, and keep the result with why it was asked."""
    reduced, project, why = _reduce(_name(name), data)
    name = project["name"]
    if "topic" in reduced:
        report, links = verdict.explore(github, reduced, say)
        if not any(links):
            raise Problem(f"{name} was not saved: its quote was not found in the source.")
    else:
        report = verdict.check(github, reduced, say)
    entry = {
        "date": today(),
        "why": why,
        "revision": project["revision"],
        "release": project.get("release", ""),
        "report": clean(report),
        "input": reduced,
    }
    path = _path("saved", name)
    record = _kept(path, f"save {name}")
    older = record["entries"] if record else []
    replaced = [e["date"] for e in older if _key(e["why"]) == _key(why)]
    _write(path, {"name": name, "entries": _merge([entry], older)})
    again = f" again, replacing the entry from {replaced[0]}" if replaced else ""
    shown = why if len(why) <= 1000 else f"{why[:1000]}... (all of it: gitdig saved {name})"
    return (
        f"Saved {name}{again}: {shown}\n"
        f"Reopen it with gitdig saved {name}, or remove it with gitdig unsave {name}."
    )


def listing(first: int, say: Say) -> str:
    """Every saved project, newest first, with the date and each reason it was saved."""
    found = []
    for path in sorted(_folder("saved").glob("*.json")):
        try:
            record = _load(path)
        except Damaged as error:
            say(f"Skipped {path}: {error}. gitdig left it as it is.")
            continue
        if record:
            newest = max(entry["date"] for entry in record["entries"])
            with contextlib.suppress(OSError):
                found.append(((newest, path.stat().st_mtime_ns), record, path))
    if not found:
        return f"Nothing is saved yet. To save a project from a result: {HOW}."
    found.sort(key=lambda item: item[0], reverse=True)
    blocks = []
    for (newest, _), record, path in found:
        whys = [f"  {one_line(entry['why'])}" for entry in record["entries"]]
        blocks.append(("\n".join([f"{record['name']} ({newest})", *whys]), path))
    head = (
        f"{_count(len(found), 'saved project')}, newest first. "
        "Open one with gitdig saved OWNER/NAME."
    )
    return _fit(head, blocks, first, "gitdig saved", ("project", "projects"))


def entries(name: str, first: int) -> str:
    """One saved project's entries, newest first, each with its stored report."""
    name = _name(name)
    path = _path("saved", name)
    record = _kept(path, f"open {name}")
    if record is None:
        if _path("removed", name).exists():
            raise Problem(
                f"{name} is not saved: it was removed. gitdig unsave {name} --undo brings it back."
            )
        raise Problem(f"{name} is not saved. gitdig saved lists what is; to save it: {HOW}.")
    name = record["name"]
    blocks = []
    for entry in record["entries"]:
        lines = [
            "",
            f"Date: {entry['date']}",
            f"Why: {one_line(entry['why'])}",
            f"Commit: {entry['revision']}",
            f"Release: {one_line(entry['release']) or 'none'}",
            "Report:",
            clean(entry["report"]),
        ]
        blocks.append(("\n".join(lines), path))
    head = f"{name}: {_count(len(blocks), 'entry', 'entries')}, newest first."
    return _fit(head, blocks, first, f"gitdig saved {name}", ("entry", "entries"))


def unsave(name: str) -> str:
    """Move the project to the removed folder, with what an earlier removal left there."""
    name = _name(name)
    path, removed = _path("saved", name), _path("removed", name)
    record = _kept(path, f"remove {name}")
    if record is None:
        if removed.exists():
            raise Problem(
                f"{name} is not saved: it was removed. gitdig unsave {name} --undo brings it back."
            )
        raise Problem(f"{name} is not saved. gitdig saved lists what is.")
    name = record["name"]
    earlier = _kept(removed, f"remove {name}")
    kept = _merge(record["entries"], earlier["entries"] if earlier else [])
    _write(removed, {"name": name, "entries": kept})
    _unlink(path)
    return f"Removed {name}. gitdig unsave {name} --undo brings it back."


def undo(name: str) -> str:
    """Bring a removed project back with all its entries, beside any saved since."""
    name = _name(name)
    path, removed = _path("saved", name), _path("removed", name)
    record = _kept(removed, f"bring back {name}")
    if record is None:
        saved = f" It is saved: gitdig saved {name}" if path.exists() else ""
        raise Problem(f"{name} was not removed, so there is nothing to bring back.{saved}")
    current = _kept(path, f"bring back {name}")
    kept = _merge(current["entries"] if current else [], record["entries"])
    name = current["name"] if current else record["name"]
    _write(path, {"name": name, "entries": kept})
    _unlink(removed)
    return (
        f"Brought back {name} with {_count(len(kept), 'entry', 'entries')}. "
        f"Reopen it with gitdig saved {name}"
    )


# The input


def _name(text: str) -> str:
    if not NAME.fullmatch(text.strip()):
        raise Problem(f'"{one_line(text)}" is not OWNER/NAME.')
    return text.strip()


def _reduce(name: str, data: object) -> tuple[dict, dict, str]:
    """The input with only that project, the project's part of it, and why it was saved. The whole
    input is first checked as gitdig check does, so a refusal names the same field."""
    if isinstance(data, dict) and "topic" in data:
        _, jobs = verdict.parse_exploration(data)
        reduced = _cleaned({**data, "jobs": [_pick(name, jobs)]})
        project = reduced["jobs"][0]
        return reduced, project, f"{one_line(reduced['topic'])}: {one_line(project['job'])}"
    if isinstance(data, dict) and "current" in data:
        _, current, alternatives = verdict.parse_comparison(data)
        if current["name"].lower() == name.lower():
            raise Problem(
                f"{current['name']} is the tool in use, so it was not saved. "
                f"It could be {_names(alternatives)}."
            )
        reduced = _cleaned({**data, "alternatives": [_pick(name, alternatives)]})
        why = f"Instead of {reduced['current']['name']}: {one_line(reduced['reason'])}"
        return reduced, reduced["alternatives"][0], why
    verdict.parse(data)
    reduced = _cleaned({**data, "repositories": [_pick(name, data["repositories"])]})
    why = "; ".join(one_line(must_have) for must_have in reduced["must_haves"])
    return reduced, reduced["repositories"][0], why


def _pick(name: str, projects: list[dict]) -> dict:
    for project in projects:
        if project["name"].lower() == name.lower():  # GitHub ignores case in names.
            return project
    raise Problem(
        f"{name} is not in this result, so it was not saved. It could be {_names(projects)}."
    )


def _names(projects: list[dict]) -> str:
    names = [project["name"] for project in projects]
    return f"{', '.join(names[:-1])} or {names[-1]}" if len(names) > 1 else names[0]


def _cleaned(value: object) -> object:
    """Every string in the input without control or invisible characters, as printed text is."""
    if isinstance(value, str):
        return clean(value)
    if isinstance(value, list):
        return [_cleaned(item) for item in value]
    if isinstance(value, dict):
        return {key: _cleaned(item) for key, item in value.items()}
    return value


def _key(why: str) -> str:
    return one_line(why).casefold()


def _merge(newer: list[dict], older: list[dict]) -> list[dict]:
    """Both lists' entries, newest first. An older entry with the same why as a newer one gives way,
    as it does when that why is saved again."""
    whys = {_key(entry["why"]) for entry in newer}
    kept = newer + [entry for entry in older if _key(entry["why"]) not in whys]
    return sorted(kept, key=lambda entry: entry["date"], reverse=True)


# Files


def _folder(kind: str) -> Path:
    return Path.home() / ".gitdig" / kind


def _file_name(name: str) -> str:
    # An owner has no underscore, so the first one ends it: two names never share a file, and
    # without a slash no name leaves the folder. GitHub ignores case in names, so this does too.
    owner, repo = name.lower().split("/")
    return f"{owner}_{repo}.json"


def _path(kind: str, name: str) -> Path:
    return _folder(kind) / _file_name(name)


def _json(path: Path) -> object:
    """The JSON in this file, None when there is no file, or Damaged saying why it is not JSON."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except OSError as error:
        raise Damaged(f"it could not be read ({error.strerror})") from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise Damaged("it is not JSON") from None


def _load(path: Path) -> dict | None:
    """The project in this file, None when there is none, or Damaged saying why it is not one."""
    record = _json(path)
    if record is None:
        return None
    name = record.get("name") if isinstance(record, dict) else None
    found = record.get("entries") if isinstance(record, dict) else None
    if not (
        isinstance(name, str)
        and NAME.fullmatch(name)
        and _file_name(name) == path.name
        and isinstance(found, list)
        and found
        and all(_entry(entry) for entry in found)
    ):
        raise Damaged("it is not a project gitdig saved")
    return record


def _entry(entry: object) -> bool:
    return isinstance(entry, dict) and all(
        k in entry and rule(entry[k]) for k, rule in ENTRY.items()
    )


def _kept(path: Path, doing: str) -> dict | None:
    try:
        return _load(path)
    except Damaged as error:
        raise Problem(
            f"{path}: {error}, so gitdig left it as it is and did not {doing}. "
            "Move that file somewhere else, then try again."
        ) from None


def _write(path: Path, record: dict, new: bool = False) -> None:
    """Through a temporary file in the same folder and os.replace, so no one reads half a file.
    A new file never replaces one already there: FileExistsError then."""
    text = json.dumps(record, ensure_ascii=False, indent=2) + "\n"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".", suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                out.write(text)
                out.flush()
                os.fsync(out.fileno())
            if new:
                os.link(temporary, path)
                os.unlink(temporary)
            else:
                os.replace(temporary, path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(temporary)
            raise
    except FileExistsError:
        raise
    except OSError as error:
        raise _unwritable(path.parent, error) from None


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError as error:
        raise _unwritable(path.parent, error) from None


def _unwritable(folder: Path, error: OSError) -> Problem:
    return Problem(
        f"gitdig could not write to {folder} ({error.strerror}). A sandbox may block it, as Codex's "
        "does: allow this one gitdig command to write there, then run it again."
    )


# Output


def _count(number: int, noun: str, plural: str = "") -> str:
    return f"{number} {noun if number == 1 else plural or noun + 's'}"


def _fit(
    head: str, blocks: list[tuple[str, Path]], first: int, command: str, nouns: tuple[str, str]
) -> str:
    """The head, then the blocks from number first on, as many as one call can print, then which
    were left out and the command that prints them. A block longer than a whole call shows its
    start and names the file that holds all of it."""
    if not 1 <= first <= len(blocks):
        there = _count(len(blocks), *nouns)
        raise Problem(f"--from takes a number from 1 to {len(blocks)}: there are {there}.")
    room = BUDGET - len(head) - 400  # What was left out and the next command.
    parts, number = [head], first
    for text, path in blocks[first - 1 :]:
        if len(text) + 1 > room:
            if number > first:
                break
            keep = max(room - 300, 0)
            text = (
                f"{text[:keep]}\n"
                f"(Cut: this shows {keep:,} of {len(text):,} characters. All of it is in {path}.)"
            )
        parts.append(text)
        room -= len(text) + 1
        number += 1
    if number <= len(blocks):
        older = _count(len(blocks) - number + 1, *(f"older {noun}" for noun in nouns))
        parts.append(f"Left out {older}. Next: {command} --from {number}")
    return "\n".join(parts)
