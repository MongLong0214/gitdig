import json
import os
import shlex

import httpx
import pytest

from gitdig import saved

INSTANT = {
    "src/live.py": "def live(audio):\n    for word in listen(audio):\n        print(word, flush=True)\n",
    "README.md": "# instant\nShows each word as it is heard.\nNo speaker names yet.\nNeeds a GPU.\n",
}
STEMS = {"README.md": "# stems\nSplits any song into vocals, drums and bass.\n"}
REOPEN = "Reopen it with gitdig saved {0}, or remove it with gitdig unsave {0}.\n"


@pytest.fixture(autouse=True)
def on(monkeypatch):
    """Saves made on this day, local time."""

    def on(day: str) -> None:
        monkeypatch.setattr(saved, "today", lambda: day)

    on("2026-12-30")
    return on


@pytest.fixture
def shas(world, captions) -> dict[str, str]:
    return {
        "acme/captions": captions,
        "acme/instant": world.add_repo("acme/instant", INSTANT),
        "acme/stems": world.add_repo("acme/stems", STEMS),
    }


def claim(number: int, status: str, path: str, quote: str, reason: str = "Shown.") -> dict:
    return {"number": number, "status": status, "reason": reason, "path": path, "quote": quote}


def repository(name: str, sha: str, *claims: dict, catch: str = "Needs a microphone.") -> dict:
    return {
        "name": name,
        "revision": sha,
        "release": "",
        "kind": "app",
        "gets": "Live captions in the terminal.",
        "catch": catch,
        "start": "Run captions --live",
        "checks": list(claims),
    }


def needs_result(shas: dict, catch: str = "Needs a microphone.") -> dict:
    return {
        "must_haves": ["Timestamps while speaking", "Runs locally"],
        "repositories": [
            repository(
                "acme/captions",
                shas["acme/captions"],
                claim(1, "met", "src/stream.py", "print(segment.start, segment.text)"),
                claim(2, "met", "examples/live demo.py", "stream(microphone(), local=True)"),
                catch=catch,
            ),
            repository(
                "acme/instant",
                shas["acme/instant"],
                claim(1, "unmet", "README.md", "Shows each word as it is heard.", "No timestamps."),
            ),
        ],
    }


def job(text: str, name: str, sha: str, path: str, quote: str) -> dict:
    return {
        "job": text,
        "name": name,
        "revision": sha,
        "kind": "app",
        "gets": "One command.",
        "catch": "Needs Python 3.11.",
        "path": path,
        "quote": quote,
    }


def topic_result(shas: dict) -> dict:
    return {
        "topic": "Audio & Music",
        "jobs": [
            job(
                "Split a song into stems",
                "acme/stems",
                shas["acme/stems"],
                "README.md",
                "Splits any song into vocals, drums and bass.",
            ),
            job(
                "Caption a live talk",
                "acme/captions",
                shas["acme/captions"],
                "src/stream.py",
                "print(segment.start, segment.text)",
            ),
        ],
    }


def alternative(name: str, sha: str, better: str, gain: dict) -> dict:
    return {
        "name": name,
        "revision": sha,
        "release": "",
        "kind": "app",
        "gets": "Captions word by word.",
        "start": "Run instant --live",
        "better": better,
        "gain": gain,
        "loss": {"says": "No speaker names.", "evidence": []},
        "blocker": {"says": "Needs a GPU.", "evidence": []},
    }


def tool_result(shas: dict) -> dict:
    gain = {
        "says": "Prints each word as it is heard.",
        "evidence": [
            {"of": "alternative", "path": "src/live.py", "quote": "print(word, flush=True)"},
            {
                "of": "current",
                "path": "src/stream.py",
                "quote": "print(segment.start, segment.text)",
            },
        ],
    }
    return {
        "current": {
            "name": "acme/captions",
            "revision": shas["acme/captions"],
            "kind": "app",
            "gets": "Live captions in the terminal.",
        },
        "reason": "Captions arrive a sentence late.",
        "alternatives": [
            alternative("acme/instant", shas["acme/instant"], "yes", gain),
            alternative(
                "acme/stems", shas["acme/stems"], "unknown", {"says": "Unclear.", "evidence": []}
            ),
        ],
    }


SHAPES = {
    "must_haves": (
        needs_result,
        "acme/captions",
        "repositories",
        "Timestamps while speaking; Runs locally",
    ),
    "topic": (topic_result, "acme/captions", "jobs", "Audio & Music: Caption a live talk"),
    "current": (
        tool_result,
        "acme/instant",
        "alternatives",
        "Instead of acme/captions: Captions arrive a sentence late.",
    ),
}


def only(data: dict, key: str, name: str) -> dict:
    return {**data, key: [project for project in data[key] if project["name"] == name]}


def stored(home, name: str, kind: str = "saved") -> dict:
    return json.loads((home / ".gitdig" / kind / f"{name.replace('/', '_')}.json").read_text())


@pytest.mark.parametrize("shape", SHAPES)
def test_each_shape_saves_that_one_project_as_checked(shape, world, shas, run, isolated):
    make, name, key, why = SHAPES[shape]
    data = make(shas)

    code, out, err = run("save", name.upper(), stdin=data)

    assert code == 0
    assert err == ""
    assert out == f"Saved {name}: {why}\n" + REOPEN.format(name)
    folder = isolated / ".gitdig" / "saved"
    assert [path.name for path in folder.iterdir()] == [f"{name.replace('/', '_')}.json"]
    record = stored(isolated, name)
    (entry,) = record["entries"]
    reduced = only(data, key, name)
    assert record["name"] == name
    assert entry == {
        "date": "2026-12-30",
        "why": why,
        "revision": shas[name],
        "release": "",
        "report": entry["report"],
        "input": reduced,
    }
    _, checked, _ = run("check", stdin=reduced)
    assert entry["report"] == checked.removesuffix("\n")
    assert "Catch: " in entry["report"] or shape == "current"


@pytest.mark.parametrize("shape", SHAPES)
def test_save_sends_no_token_and_nothing_beyond_the_check(shape, world, shas, run, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "a-token")
    make, name, key, _ = SHAPES[shape]
    data = make(shas)
    run("check", stdin=only(data, key, name))
    checked = [str(request.url) for request in world.requests]
    world.requests.clear()

    code, _, _ = run("save", name, stdin=data)

    assert code == 0
    assert [str(request.url) for request in world.requests] == checked
    assert not world.sent("api.github.com")
    assert not any("authorization" in request.headers for request in world.requests)


def test_one_project_from_two_questions_keeps_both_reasons(world, shas, run, on, isolated):
    run("save", "acme/captions", stdin=needs_result(shas))
    on("2026-12-31")
    code, out, _ = run("save", "acme/captions", stdin=topic_result(shas))

    assert code == 0
    assert out == "Saved acme/captions: Audio & Music: Caption a live talk\n" + REOPEN.format(
        "acme/captions"
    )
    assert len(list((isolated / ".gitdig" / "saved").iterdir())) == 1
    _, out, _ = run("saved")
    assert out == (
        "1 saved project, newest first. Open one with gitdig saved OWNER/NAME.\n"
        "acme/captions (2026-12-31)\n"
        "  Audio & Music: Caption a live talk\n"
        "  Timestamps while speaking; Runs locally\n"
    )


def test_the_same_why_saved_again_replaces_that_entry(world, shas, run, on, isolated):
    run("save", "acme/captions", stdin=needs_result(shas))
    on("2026-12-31")

    code, out, _ = run("save", "acme/captions", stdin=needs_result(shas, catch="Needs a mic."))

    assert code == 0
    assert out.splitlines()[0] == (
        "Saved acme/captions again, replacing the entry from 2026-12-30: "
        "Timestamps while speaking; Runs locally"
    )
    (entry,) = stored(isolated, "acme/captions")["entries"]
    assert entry["date"] == "2026-12-31"
    assert "Catch: Needs a mic.\n" in entry["report"]


def test_saved_projects_reopen_with_no_network(world, shas, run, on, monkeypatch):
    captions = shas["acme/captions"]
    on("2026-12-29")
    run("save", "acme/instant", stdin=tool_result(shas))
    on("2026-12-30")
    run("save", "acme/captions", stdin=needs_result(shas))

    def fail(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"gitdig sent {request.url}")

    def no_client(*args, **kwargs):
        raise AssertionError("gitdig made a network client")

    world.override = fail
    world.requests.clear()
    monkeypatch.setattr(httpx, "Client", no_client)

    code, out, err = run("saved")

    assert (code, err) == (0, "")
    assert out == (
        "2 saved projects, newest first. Open one with gitdig saved OWNER/NAME.\n"
        "acme/captions (2026-12-30)\n"
        "  Timestamps while speaking; Runs locally\n"
        "acme/instant (2026-12-29)\n"
        "  Instead of acme/captions: Captions arrive a sentence late.\n"
    )

    code, out, err = run("saved", "ACME/Captions")

    assert (code, err) == (0, "")
    assert out == (
        "acme/captions: 1 entry, newest first.\n"
        "\n"
        "Date: 2026-12-30\n"
        "Why: Timestamps while speaking; Runs locally\n"
        f"Commit: {captions}\n"
        "Release: none\n"
        "Report:\n"
        "Fits: acme/captions\n"
        "https://github.com/acme/captions\n"
        "Live captions in the terminal.\n"
        "\n"
        "Kind: app\n"
        "Catch: Needs a microphone.\n"
        "Start: Run captions --live\n"
        "\n"
        "Must-haves:\n"
        "  met      Timestamps while speaking: Shown.\n"
        f"           https://github.com/acme/captions/blob/{captions}/src/stream.py#L5-L5\n"
        "  met      Runs locally: Shown.\n"
        f"           https://github.com/acme/captions/blob/{captions}/examples/live%20demo.py#L1-L1\n"
    )
    assert world.requests == []


def test_nothing_saved_says_how_to_save(run):
    code, out, err = run("saved")

    assert (code, err) == (0, "")
    assert out == (
        "Nothing is saved yet. To save a project from a result: gitdig save OWNER/NAME < "
        "verdict.json, with the same JSON that gitdig check read.\n"
    )


def test_unsave_and_undo_bring_back_every_entry(world, shas, run, on, isolated):
    run("save", "acme/captions", stdin=needs_result(shas))
    on("2026-12-31")
    run("save", "acme/captions", stdin=topic_result(shas))
    before = stored(isolated, "acme/captions")

    code, out, _ = run("unsave", "Acme/Captions")

    assert code == 0
    assert out == "Removed acme/captions. gitdig unsave acme/captions --undo brings it back.\n"
    assert run("saved")[1].startswith("Nothing is saved yet.")
    assert run("saved", "acme/captions")[2] == (
        "acme/captions is not saved: it was removed. "
        "gitdig unsave acme/captions --undo brings it back.\n"
    )

    code, out, _ = run("unsave", "acme/captions", "--undo")

    assert code == 0
    assert out == (
        "Brought back acme/captions with 2 entries. Reopen it with gitdig saved acme/captions\n"
    )
    assert stored(isolated, "acme/captions") == before
    assert list((isolated / ".gitdig" / "removed").iterdir()) == []
    assert run("unsave", "acme/captions", "--undo")[2] == (
        "acme/captions was not removed, so there is nothing to bring back. "
        "It is saved: gitdig saved acme/captions\n"
    )


def test_undo_after_saving_again_loses_neither(world, shas, run, on, isolated):
    run("save", "acme/captions", stdin=needs_result(shas))
    run("unsave", "acme/captions")
    on("2026-12-31")
    run("save", "acme/captions", stdin=topic_result(shas))

    code, out, _ = run("unsave", "acme/captions", "--undo")

    assert code == 0
    assert "with 2 entries" in out
    whys = [entry["why"] for entry in stored(isolated, "acme/captions")["entries"]]
    assert whys == ["Audio & Music: Caption a live talk", "Timestamps while speaking; Runs locally"]

    # Removed again after saving once more: the removed folder keeps both removals.
    run("unsave", "acme/captions")
    on("2027-01-01")
    run("save", "acme/instant", stdin=tool_result(shas))
    run("save", "acme/captions", stdin=needs_result(shas, catch="Needs a mic."))
    run("unsave", "acme/captions")
    run("unsave", "acme/captions", "--undo")
    entries = stored(isolated, "acme/captions")["entries"]
    assert [(entry["date"], entry["why"]) for entry in entries] == [
        ("2027-01-01", "Timestamps while speaking; Runs locally"),
        ("2026-12-31", "Audio & Music: Caption a live talk"),
    ]
    assert "Catch: Needs a mic.\n" in entries[0]["report"]


def test_a_name_not_in_the_result_or_the_tool_in_use_is_refused(world, shas, run, isolated):
    code, out, err = run("save", "acme/other", stdin=needs_result(shas))

    assert (code, out) == (1, "")
    assert err == (
        "acme/other is not in this result, so it was not saved. "
        "It could be acme/captions or acme/instant.\n"
    )

    code, _, err = run("save", "ACME/captions", stdin=tool_result(shas))

    assert code == 1
    assert err == (
        "acme/captions is the tool in use, so it was not saved. "
        "It could be acme/instant or acme/stems.\n"
    )
    assert run("save", "captions", stdin=needs_result(shas))[2] == (
        '"captions" is not OWNER/NAME.\n'
    )
    assert world.requests == []
    assert not (isolated / ".gitdig").exists()


def test_a_job_whose_quote_is_not_found_is_not_saved(world, shas, run, isolated):
    data = topic_result(shas)
    data["jobs"][1]["quote"] = "for segment in transcribe(audio, live=True):"

    code, out, err = run("save", "acme/captions", stdin=data)

    assert (code, out) == (1, "")
    assert err == (
        "acme/captions (Caption a live talk): quote not found in src/stream.py, so it is not "
        "recommended. Copy it again from gitdig read "
        f"acme/captions@{shas['acme/captions']} src/stream.py\n"
        "acme/captions was not saved: its quote was not found in the source.\n"
    )
    assert not (isolated / ".gitdig").exists()
    assert run("save", "acme/stems", stdin=data)[0] == 0


def test_a_damaged_file_is_named_and_left_as_it_is(world, shas, run, isolated):
    run("save", "acme/instant", stdin=tool_result(shas))
    folder = isolated / ".gitdig" / "saved"
    damaged, unknown = folder / "acme_captions.json", folder / "notes.json"
    damaged.write_text("{not json")
    unknown.write_text('{"name": "acme/captions", "entries": []}')

    code, out, err = run("saved")

    assert code == 0
    assert out.splitlines()[1] == "acme/instant (2026-12-30)"
    assert err == (
        f"Skipped {damaged}: it is not JSON. gitdig left it as it is.\n"
        f"Skipped {unknown}: it is not a project gitdig saved. gitdig left it as it is.\n"
    )
    left = f"{damaged}: it is not JSON, so gitdig left it as it is and did not"
    code, _, err = run("save", "acme/captions", stdin=needs_result(shas))
    assert code == 1
    assert err == f"{left} save acme/captions. Move that file somewhere else, then try again.\n"
    assert run("saved", "acme/captions")[2].startswith(f"{left} open acme/captions.")
    assert run("unsave", "acme/captions")[2].startswith(f"{left} remove acme/captions.")
    assert damaged.read_text() == "{not json"
    assert unknown.read_text() == '{"name": "acme/captions", "entries": []}'
    assert sorted(path.name for path in folder.iterdir()) == [
        "acme_captions.json",
        "acme_instant.json",
        "notes.json",
    ]


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")
def test_a_folder_that_cannot_be_written_is_named(world, shas, run, isolated):
    folder = isolated / ".gitdig" / "saved"
    folder.mkdir(parents=True)
    folder.chmod(0o500)
    try:
        code, out, err = run("save", "acme/captions", stdin=needs_result(shas))
    finally:
        folder.chmod(0o700)

    assert (code, out) == (1, "")
    assert err == (
        f"gitdig could not write to {folder} (Permission denied). A sandbox may block it, as "
        "Codex's does: allow this one gitdig command to write there, then run it again.\n"
    )
    assert list(folder.iterdir()) == []


def one_need(name: str, sha: str, need: str) -> dict:
    checks = [claim(1, "met", "src/stream.py", "print(segment.start, segment.text)")]
    return {"must_haves": [need], "repositories": [repository(name, sha, *checks)]}


def every_page(run, *argv: str) -> list[str]:
    """A call and every next command it prints."""
    outputs = []
    while argv:
        code, out, err = run(*argv)
        assert (code, err) == (0, "")
        assert len(out) <= 25_000
        outputs.append(out)
        nexts = [line.split("Next: ")[1] for line in out.splitlines() if "Next: " in line]
        argv = tuple(shlex.split(nexts[0])[1:]) if nexts else ()
        assert len(outputs) < 10
    return outputs


def test_output_fits_one_call_and_says_what_it_left_out(world, captions, run, on):
    files = world.repos["acme/captions"]["files"]
    needs = []
    for index, name in enumerate(["acme/older", "acme/newer"]):
        sha = world.add_repo(name, files)
        for entry in range(6):
            on(f"2026-12-{index * 6 + entry + 1:02d}")
            needs.append(f"Need {index}.{entry} " + "x" * 2_500)
            assert run("save", name, stdin=one_need(name, sha, needs[-1]))[0] == 0

    pages = every_page(run, "saved")

    assert len(pages) == 2
    assert pages[0].splitlines()[1] == "acme/newer (2026-12-12)"
    assert pages[0].splitlines()[-1] == "Left out 1 older project. Next: gitdig saved --from 2"
    assert pages[1].splitlines()[1] == "acme/older (2026-12-06)"
    assert all(need in "".join(pages) for need in needs)

    pages = every_page(run, "saved", "acme/newer")

    assert len(pages) == 2
    assert pages[0].splitlines()[-1] == (
        "Left out 2 older entries. Next: gitdig saved acme/newer --from 5"
    )
    shown = [line for page in pages for line in page.splitlines() if line.startswith("Why: ")]
    assert shown == [f"Why: {need}" for need in reversed(needs[6:])]


def test_one_entry_longer_than_a_call_shows_its_start_and_its_file(world, captions, run, isolated):
    run("save", "acme/captions", stdin=one_need("acme/captions", captions, "y" * 30_000))
    path = isolated / ".gitdig" / "saved" / "acme_captions.json"

    for argv in [("saved",), ("saved", "acme/captions")]:
        code, out, err = run(*argv)

        assert (code, err) == (0, "")
        assert len(out) <= 25_000
        assert f"characters. All of it is in {path}.)" in out
        assert "Next:" not in out
