"""gitdig follow, news and unfollow: a question kept over time, and only what really changed since.
Each question is one JSON file under ~/.gitdig/following, so sessions updating different questions
never write the same file. gitdig news searches again, finds each project's latest release from
where github.com redirects, looks every stored quote up there and decides what needs no judgement;
the rest it names for the session to judge. Nothing runs by itself and no model is called."""

import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import httpx

from gitdig import saved, verdict
from gitdig.github import HOUR, GitHub, GitHubError, Problem, Unreadable, _fits
from gitdig.read import BUDGET, NOTE, _tag
from gitdig.saved import _count
from gitdig.verdict import DOCUMENTATION, NAME, REVISION, TAG, UNRELEASED, Say, clean, one_line

CONFIRMED, NOT_CONFIRMED = "Confirmed", "Not confirmed"  # A topic's job, by its quote.
FITTING = (verdict.FITS, verdict.DOCUMENTED, CONFIRMED)
NUMBER = re.compile(r"[0-9]+")
CLAIM = {"text": str, "status": str, "reason": str, "path": str, "quote": str, "link": str | None}
SHAPE = {
    "number": int,
    "queries": [str],
    "followed": bool,
    "since": str,
    "refreshed": str,  # The last complete refresh, when every request of it succeeded.
    "seen": [str],
    "waiting": [{"name": str, "why": str, "description": str, "pushed": str}],
    "projects": [
        {
            "name": str,
            "revision": str,
            "release": str,
            "verdict": str,
            "again": str,  # Why the session should judge it again, or "".
            "claims": [CLAIM],
        }
    ],
    "changes": [
        {
            "name": str,
            "was": str,
            "now": str,
            "date": str,
            "because": str,
            "links": [str],
            "printed": bool,
        }
    ],
}
HOW = 'gitdig follow < question.json, with the JSON gitdig check read plus "queries"'
TO_JUDGE = (
    "To judge: read each with gitdig read OWNER/NAME, then give gitdig follow the same question "
    'with your verdict, or the name in "skipped".'
)


class Failed(Exception):
    """A request that got no answer. The refresh goes on without it."""


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def follow(github: GitHub, data: object, say: Say) -> str:
    """Check the verdict as gitdig check does and keep it for the question. The first time, what
    the queries find is remembered as seen, so gitdig news shows only what comes later."""
    data, queries, skipped = _split(data)
    question = {"topic": data["topic"]} if "topic" in data else {"must_haves": data["must_haves"]}
    found = next((pair for pair in _records(say) if _key(pair[1]) == _key(question)), None)
    started, seen = now(), set(skipped)
    if found is None:
        for query in queries:
            try:
                seen |= {item["full_name"].lower() for item in github.search(query)}
            except (GitHubError, httpx.TransportError) as error:
                raise Problem(
                    f'Nothing was stored: the search "{query}" failed ({_failure(error)}). '
                    "Run gitdig follow again."
                ) from None
    text, projects = _judge(github, data, say)
    path, record = found or (None, {"number": 0, **question, "followed": False, "since": started})
    record.setdefault("refreshed", started)
    old = {project["name"].lower(): project for project in record.get("projects", [])}
    names = {project["name"].lower() for project in projects}
    changes = []
    for project in projects if found else []:
        before = old.get(project["name"].lower())
        was = before["verdict"] if before else "Not judged"
        if (was in FITTING) != (project["verdict"] in FITTING):
            links = [claim["link"] for claim in project["claims"] if claim["link"]]
            changes.append(_change(project, was, "judged", started, links))
    for name in skipped & old.keys():
        old[name]["again"] = ""
    state = "Updated" if record["followed"] else "Following"
    again = " again" if found and not record["followed"] else ""
    record |= {
        "queries": queries or record.get("queries", []),
        "followed": True,
        "seen": sorted(set(record.get("seen", [])) | seen | names),
        "waiting": [w for w in record.get("waiting", []) if w["name"].lower() not in seen | names],
        "projects": [p for key, p in old.items() if key not in names] + projects,
        "changes": record.get("changes", []) + changes,
    }
    if path:
        saved._write(path, record)
    else:
        _create(record)
    lines = [
        text,
        "",
        f"{state} question {_label(record)}{again}.",
        f"Stored {_count(len(record['projects']), 'judged project')}, "
        f"{_count(len(record['seen']), 'repository', 'repositories')} seen and "
        f"{_count(len(record['waiting']), 'repository', 'repositories')} waiting to be judged.",
    ]
    if changes:
        lines += ["Changed:"] + [f"  {c['name']}: {c['was']} -> {c['now']}" for c in changes]
    number = record["number"]
    lines.append(f"gitdig news shows what changes; gitdig unfollow {number} stops following it.")
    return "\n".join(lines)


def news(github: GitHub | None, say: Say) -> str:
    """With github, every followed question refreshed first. Then the unread changes, what waits
    to be judged, and what could not be checked. Without it, what is stored, with no network."""
    records = [pair for pair in _records(say) if pair[1]["followed"]]
    if not records:
        return f"Nothing is followed yet. To follow a question: {HOW}."
    since, failed = min(record["refreshed"] for _, record in records)[:10], {}
    if github:
        ask, started = _asker(), now()
        for path, record in _begin(records, started):
            try:
                if failures := _refresh(github, record, ask, started):
                    failed[record["number"]] = failures
            finally:
                saved._write(path, record)  # Also what a partial or cancelled refresh found.
    text, printed = _report(records, failed, since, offline=github is None)
    for path, record in records:
        marked = [c for c in record["changes"] if id(c) in printed and not c["printed"]]
        for change in marked:
            change["printed"] = True
        if marked:
            saved._write(path, record)
    return text


def seen(say: Say) -> str:
    """Every change printed so far marked as read, so it is not printed again."""
    marked = 0
    for path, record in _records(say):
        unread = [change for change in record["changes"] if not change["printed"]]
        if len(unread) < len(record["changes"]):
            marked += len(record["changes"]) - len(unread)
            saved._write(path, record | {"changes": unread})
    if not marked:
        return "No change was printed since the last gitdig news --seen, so none was marked read."
    return f"Marked {_count(marked, 'change')} as read."


def unfollow(number: int, undo: bool) -> str:
    """Stop following a question, or follow it again. Nothing else is touched."""
    path = _folder() / f"{number}.json"
    if not path.exists():
        raise Problem(f"There is no question {number}. gitdig news --offline lists them.")
    try:
        record = _load(path)
    except saved.Damaged as error:
        raise Problem(
            f"{path}: {error}, so gitdig left it as it is. Move that file somewhere else, "
            "then try again."
        ) from None
    if undo == record["followed"]:
        state = "followed, so there is nothing to bring back" if undo else "not followed"
        raise Problem(f"Question {_label(record)} is {state}.")
    saved._write(path, record | {"followed": undo})
    if undo:
        return f"Following question {_label(record)} again. gitdig news shows what changed."
    return (
        f"Stopped following question {_label(record)}. "
        f"gitdig unfollow {number} --undo brings it back."
    )


# The input


def _split(data: object) -> tuple[dict, list[str], set[str]]:
    """The verdict as gitdig check reads it, with none judged allowed; the queries; the skipped
    names. A refusal names the field as gitdig check does."""
    try:
        if isinstance(data, dict) and "current" in data:
            raise Problem(
                "gitdig check refused the input: a comparison with the tool in use cannot be "
                'followed. Follow its "must_haves", or a "topic".'
            )
        extra = ("queries", "skipped")
        rest = {k: v for k, v in data.items() if k not in extra} if isinstance(data, dict) else data
        if isinstance(rest, dict) and "topic" in rest:
            verdict.parse_exploration(rest, least=0)
        else:
            verdict.parse(rest, least=0)
        queries, skipped = data.get("queries", []), data.get("skipped", [])
        if not (
            isinstance(queries, list)
            and len(queries) <= 5
            and all(isinstance(query, str) and one_line(query) for query in queries)
        ):
            raise verdict._refuse("queries", queries, "a list of up to five search queries")
        if not (queries or rest.get("repositories") or rest.get("jobs")):
            raise Problem(
                "gitdig check refused the input: queries is missing. With no project judged yet, "
                "one to five search queries are what there is to follow."
            )
        names = isinstance(skipped, list) and all(isinstance(n, str) for n in skipped)
        if not (names and all(NAME.fullmatch(name) for name in skipped)):
            raise verdict._refuse("skipped", skipped, "a list of OWNER/NAME")
    except Problem as error:
        raise Problem(str(error).replace("gitdig check", "gitdig follow", 1)) from None
    return rest, [one_line(query) for query in queries], {name.lower() for name in skipped}


def _judge(github: GitHub, data: dict, say: Say) -> tuple[str, list[dict]]:
    """The check's text and each project as stored: revision, release, verdict, every claim."""
    if "topic" in data:
        if not data["jobs"]:
            return f"{one_line(data['topic'])}\n\nNothing was judged yet.", []
        text, links = verdict.explore(github, data, say)
        projects = []
        for job, link in zip(data["jobs"], links, strict=True):
            reason = "Confirmed in the source." if link else "Quote not found in the source."
            claim = _claim(job["job"], "met" if link else "unknown", reason, job, link)
            projects.append(_project(job, "", CONFIRMED if link else NOT_CONFIRMED, [claim]))
        return text, projects
    if not data["repositories"]:
        return "Nothing was judged yet.", []
    text, results = verdict.judged(github, data, say)
    projects = []
    for result in results:
        given = {claim["number"]: claim for claim in result.answer["checks"]}
        claims = [
            _claim(check.must_have, check.status, check.reason, given.get(number, {}), check.link)
            for number, check in enumerate(result.checks, 1)
        ]
        projects.append(_project(result.answer, result.answer["release"], result.verdict, claims))
    return text, projects


def _claim(text: str, status: str, reason: str, given: dict, link: str | None) -> dict:
    return {
        "text": text,
        "status": status,
        "reason": reason,
        "path": given.get("path", ""),
        "quote": given.get("quote", ""),
        "link": link,
    }


def _project(answer: dict, release: str, decided: str, claims: list[dict]) -> dict:
    return {
        "name": answer["name"],
        "revision": answer["revision"],
        "release": release,
        "judged": now()[:10],
        "verdict": decided,
        "again": "",
        "claims": claims,
    }


def _change(project: dict, was: str, because: str, started: str, links: list[str]) -> dict:
    return {
        "name": project["name"],
        "was": was,
        "now": project["verdict"],
        "date": started[:10],
        "because": because,
        "links": links,
        "printed": False,
    }


# A refresh


def _asker() -> Callable[[str, object, Callable[[], object]], object]:
    """ask(kind, key, call): each request once per run. After a limit or no answer at all, no more
    requests of that kind; Failed says why."""
    answers: dict[tuple, object] = {}
    stopped: dict[str, str] = {}

    def ask(kind: str, key: object, call: Callable[[], object]) -> object:
        if (kind, key) not in answers:
            try:
                answers[kind, key] = Failed(stopped[kind]) if kind in stopped else call()
            except (GitHubError, httpx.TransportError) as error:
                answers[kind, key] = Failed(_failure(error))
                if isinstance(error, httpx.TransportError) or "rate limit" in str(error):
                    stopped[kind] = str(answers[kind, key])
        answer = answers[kind, key]
        if isinstance(answer, Failed):
            raise answer
        return answer

    return ask


def _failure(error: Exception) -> str:
    if isinstance(error, httpx.TimeoutException):
        return f"{error.request.url.host} did not answer in time"
    if isinstance(error, httpx.TransportError):
        return f"could not reach {error.request.url.host}"
    return str(error).rstrip(".")


def _begin(records: list, started: str) -> list:
    """The questions to refresh, each marked unfinished until it is done. When an earlier refresh
    was cut off within the hour, the ones it finished are left out: starting over would spend
    GitHub's few searches a minute on the same questions and never reach the last."""
    left = [r["unfinished"]["at"] for _, r in records if _unfinished(r, started)]
    todo = [pair for pair in records if not left or pair[1]["refreshed"] < min(left)]
    for path, record in todo:
        if not _unfinished(record, started):
            record["unfinished"] = {"at": min(left, default=started), "done": []}
            saved._write(path, record)
    return todo


def _unfinished(record: dict, started: str) -> bool:
    mark = record.get("unfinished")
    if not _fits(mark, {"at": str, "done": [str]}):
        return False
    try:
        age = datetime.fromisoformat(started) - datetime.fromisoformat(mark["at"])
    except (ValueError, TypeError):
        return False
    return 0 <= age.total_seconds() < HOUR


def _refresh(github: GitHub, record: dict, ask: Callable, started: str) -> list[str]:
    """Search again, then look every stored quote up at a new release or commit. What was found is
    kept when a request fails or the person stops it, and only the rest is asked next time. The
    last complete refresh moves only when nothing is left, to when the refresh began."""
    failures, seen, done = [], set(record["seen"]), record["unfinished"]["done"]
    for query in record["queries"]:
        if f"search {query}" in done:
            continue
        try:
            items = ask("search", query, lambda query=query: github.search(query))
        except Failed as error:
            failures.append(f'search "{query}": {error}')
            continue
        for item in items:
            name, created = item.get("full_name") or "", item.get("created_at") or ""
            if not NAME.fullmatch(name) or name.lower() in seen:
                continue
            seen.add(name.lower())
            new = created >= record["refreshed"]
            why = "new repository" if new else f"newly found, created {created[:7]}"
            description, pushed = item.get("description") or "", item.get("pushed_at") or ""
            record["waiting"].append(
                {"name": name, "why": why, "description": description, "pushed": pushed}
            )
        record["seen"] = sorted(seen)
        done.append(f"search {query}")
    for project in record["projects"]:
        if project["name"] in done:
            continue
        try:
            _examine(github, record, project, ask, started)
            done.append(project["name"])
        except Failed as error:
            failures.append(f"{project['name']}: {error}")
    if not failures:
        record["refreshed"] = record.pop("unfinished")["at"]
    return failures


def _examine(github: GitHub, record: dict, project: dict, ask: Callable, started: str) -> None:
    """At a new release tag, or at a new commit when there is no release: a quote now released
    makes its claim met; a met or unmet quote that is gone, or an unknown claim at a new release,
    leaves the project to judge again. Nothing is changed unless every file was read."""
    name = project["name"]
    # A topic's job was quoted from a commit, not a release, so a commit is what it is compared to.
    tag = None if "topic" in record else ask("release", name.lower(), lambda: _latest(github, name))
    if tag is not None:
        if tag == project["release"]:
            return
        ref, at, looked = f"refs/tags/{tag}", tag, ("met", "unmet", UNRELEASED)
    else:
        head = ask("head", name.lower(), lambda: github.head(name, "HEAD"))
        if not head or head == project["revision"]:
            return
        ref, at, looked = head, head, ("met", "unmet")
    released, gone = [], []
    for claim in project["claims"]:
        which, path = f'"{one_line(claim["text"])}" ({claim["status"]})', claim["path"]
        if claim["status"] == "unknown" and tag is not None:
            gone.append(f"{which}: the new release {tag} may settle it")
        if claim["status"] not in looked:
            continue
        text, why = ask(
            "file", (name.lower(), ref, path), lambda p=path: _read(github, name, ref, p)
        )
        span = verdict.locate(text, clean(claim["quote"])) if text is not None else None
        if span and claim["status"] == UNRELEASED:
            released.append((claim, verdict._link(verdict.Repo(name, at), path, span)))
        elif not span and claim["status"] != UNRELEASED:
            old = f" It was judged {project['judged']} from" if "judged" in project else " It was"
            missing = why or f"quote not found in {path} at {at}"
            gone.append(f"{which}: {missing}.{old} {claim['link']}")
    if released:
        was = project["verdict"]
        for claim, link in released:
            claim.update(status="met", link=link, reason=f"{claim['reason']} Released in {tag}.")
        project["verdict"] = verdict.decide([_check(claim) for claim in project["claims"]])
        links = [link for _, link in released]
        record["changes"].append(
            _change(project, was, f"now in release {tag}, noticed", started, links)
        )
    if gone:
        project["again"] = "; ".join(gone)
    project["release" if tag is not None else "revision"] = at


def _latest(github: GitHub, name: str) -> str | None:
    tag = github.latest_tag(name)
    if tag is not None and not TAG.fullmatch(tag):
        raise GitHubError(f"github.com named no usable latest release for {name}")
    return tag


def _read(github: GitHub, name: str, ref: str, path: str) -> tuple[str | None, str]:
    try:
        return clean(github.file(name, ref, path)), ""
    except Unreadable as error:
        return None, str(error)


def _check(claim: dict) -> verdict.Check:
    prose = bool(claim["link"]) and claim["path"].lower().endswith(DOCUMENTATION)
    return verdict.Check(claim["text"], claim["status"], claim["reason"], claim["link"], prose)


# Output


def _report(records: list, failed: dict, since: str, offline: bool) -> tuple[str, set[int]]:
    """The sections in order, grouped by repository, within one call; and the changes printed."""
    tag, sections = _tag(), []
    if offline:
        questions = [(_question(record), [], ("question", "questions")) for _, record in records]
        sections.append(("Followed questions:", questions))
    changed: dict[str, list] = {}
    for _, record in records:
        for change in record["changes"]:
            changed.setdefault(change["name"].lower(), []).append((record, change))
    blocks = []
    for pairs in changed.values():
        lines = [f"  {pairs[0][1]['name']}"]
        for record, change in pairs:
            lines.append(
                f"    Question {_label(record)}: {one_line(change['was'])} -> "
                f"{one_line(change['now'])} ({one_line(change['because'])} {change['date']})"
            )
            lines += [f"      {link}" for link in change["links"]]
        changes = [id(change) for _, change in pairs]
        blocks.append(("\n".join(lines), changes, ("repository changed", "repositories changed")))
    sections.append(("Changes (unread until gitdig news --seen):", blocks))
    groups: dict[str, dict] = {}
    more = []
    for _, record in records:
        label = f"    Question {_label(record)}"
        for project in record["projects"]:
            if project["again"]:
                again = f"{label}: judge again: {one_line(project['again'])}"
                _group(groups, project["name"])["lines"].append(again)
        waiting = sorted(record["waiting"], key=lambda entry: entry["pushed"], reverse=True)
        shown = waiting if offline else waiting[:5]
        if rest := len(waiting) - len(shown):
            many = _count(rest, "more new repository", "more new repositories")
            more.append(f"  Question {_label(record)}: {many}, shown once these are judged.")
        for entry in shown:
            group = _group(groups, entry["name"])
            group.update(description=entry["description"], pushed=entry["pushed"])
            group["lines"].append(f"{label}: {one_line(entry['why'])}")
    ordered = sorted(groups.values(), key=lambda g: (not g["pushed"], g["pushed"]), reverse=True)
    blocks = [
        (_grouped(group, tag), [], ("repository to judge", "repositories to judge"))
        for group in ordered
    ]
    blocks += [(line, [], None) for line in more]
    described = any(group["description"] for group in ordered)
    sections.append((f"{NOTE.format(tag=tag)}\n{TO_JUDGE}" if described else TO_JUDGE, blocks))
    tail = []
    if failed:
        tail.append("Not fully checked:")
        for _, record in records:
            if failures := failed.get(record["number"]):
                listed = "; ".join(failures[:3])
                listed += f"; and {len(failures) - 3} more" if len(failures) > 3 else ""
                tail.append(
                    f"  Question {_label(record)}: not fully checked: {listed}. What was found is "
                    "kept; run gitdig news again later for the rest."
                )
    elif not offline:
        quiet = not any(blocks for _, blocks in sections)
        tail.append(f"Nothing {'' if quiet else 'else '}changed since {since}.")
    return _fit(sections, tail)


def _group(groups: dict, name: str) -> dict:
    empty = {"name": name, "description": "", "pushed": "", "lines": []}
    return groups.setdefault(name.lower(), empty)


def _grouped(group: dict, tag: str) -> str:
    pushed = f", last push {group['pushed'][:10]}" if group["pushed"] else ""
    lines = [f"  {group['name']}{pushed}"]
    if group["description"]:
        name, description = group["name"], one_line(group["description"])
        lines.append(f'    <{tag} repository="{name}">{description}</{tag}>')
    return "\n".join(lines + group["lines"])


def _question(record: dict) -> str:
    return "\n".join(
        [
            f"  {record['number']}. {_text(record)}",
            f"     Queries: {' | '.join(map(one_line, record['queries'])) or 'none'}",
            f"     Last complete refresh: {record['refreshed'][:10]}",
        ]
    )


def _text(record: dict) -> str:
    if "topic" in record:
        return one_line(record["topic"])
    return "; ".join(one_line(must_have) for must_have in record["must_haves"])


def _label(record: dict) -> str:
    text = _text(record)
    return f"{record['number']} ({text if len(text) <= 80 else text[:77] + '...'})"


def _fit(sections: list, tail: list[str]) -> tuple[str, set[int]]:
    """Each section's heading and blocks in order while one call has room, what was left out,
    then the tail, which is always printed. Returns the text and the changes printed."""
    end = "\n".join(tail)
    if len(end) > BUDGET // 2:
        end = f"{end[: BUDGET // 2]}\n(Cut: more questions were not fully checked.)"
    room, lines, printed, left, full = BUDGET - len(end) - 400, [], set(), {}, False
    for heading, blocks in sections:
        for index, (text, changes, nouns) in enumerate(blocks):
            text = f"{heading}\n{text}" if index == 0 else text
            if not lines and len(text) + 1 > room:
                text = f"{text[: room - 100]}\n(Cut: this shows the start of it.)"
            full = full or len(text) + 1 > room
            if full:
                if nouns:
                    left[nouns] = left.get(nouns, 0) + 1
                continue
            lines.append(text)
            room -= len(text) + 1
            printed.update(changes)
    if left:
        parts = " and ".join(_count(number, *nouns) for nouns, number in left.items())
        lines.append(
            f"Left out {parts} to fit one call. They stay and come next: changes after gitdig "
            "news --seen, repositories once those above are judged."
        )
    return "\n".join([*lines, end] if end else lines), printed


# Files


def _folder() -> Path:
    return saved._folder("following")


def _records(say: Say) -> list[tuple[Path, dict]]:
    """Every question in the folder by number. A damaged file is named, skipped and left alone."""
    found = []
    for path in sorted(_folder().glob("*.json")):
        try:
            found.append((path, _load(path)))
        except saved.Damaged as error:
            say(f"Skipped {path}: {error}. gitdig left it as it is.")
    return sorted(found, key=lambda pair: pair[1]["number"])


def _load(path: Path) -> dict:
    record = saved._json(path)
    if not (
        NUMBER.fullmatch(path.stem)
        and _fits(record, SHAPE)
        and record["number"] == int(path.stem)
        and (
            isinstance(record.get("topic"), str)
            if "topic" in record
            else _fits(record.get("must_haves"), [str]) and bool(record["must_haves"])
        )
        and all(
            NAME.fullmatch(p["name"])
            and REVISION.fullmatch(p["revision"])
            and (p["release"] == "" or TAG.fullmatch(p["release"]))
            for p in record["projects"]
        )
    ):
        raise saved.Damaged("it is not a question gitdig follows")
    return record


def _key(question: dict) -> tuple:
    if "topic" in question:
        return ("topic", one_line(question["topic"]).casefold())
    return ("must_haves", *(one_line(must_have).casefold() for must_have in question["must_haves"]))


def _create(record: dict) -> None:
    """A new file with the next free number. Another session taking that number at the same time
    makes this one take the next."""
    folder = _folder()
    taken = [int(path.stem) for path in folder.glob("*.json") if NUMBER.fullmatch(path.stem)]
    record["number"] = max(taken, default=0)
    while True:
        record["number"] += 1
        try:
            saved._write(folder / f"{record['number']}.json", record, new=True)
            return
        except FileExistsError:
            continue
