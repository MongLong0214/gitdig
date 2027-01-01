import pytest
from conftest import BLOCK

NEEDS = ["Timestamps while speaking", "Runs locally"]


def claim(
    number: int, status: str, path: str = "", quote: str = "", reason: str = "Shown."
) -> dict:
    return {"number": number, "status": status, "reason": reason, "path": path, "quote": quote}


def answer(name: str, sha: str, *claims: dict, successor: str | None = None) -> dict:
    answer = {
        "name": name,
        "revision": sha,
        "kind": "app",
        "gets": "Live captions in the terminal.",
        "catch": "Needs a microphone.",
        "start": "Run captions --live",
        "checks": list(claims),
    }
    if successor is not None:
        answer["successor"] = successor
    return answer


def verdict(*answers: dict) -> dict:
    return {"must_haves": list(NEEDS), "repositories": list(answers)}


def fits(sha: str) -> dict:
    return answer(
        "acme/captions",
        sha,
        claim(
            1,
            "met",
            "src/stream.py",
            "for segment in transcribe(audio, timestamps=True):\n  print(segment.start, segment.text)",
        ),
        claim(2, "met", "examples/live demo.py", "stream(microphone(), local=True)"),
    )


def test_a_sessions_verdict_gets_exact_links(world, captions, run):
    code, out, err = run("check", stdin=verdict(fits(captions)))

    assert code == 0
    assert out == (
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
        f"           https://github.com/acme/captions/blob/{captions}/src/stream.py#L4-L5\n"
        "  met      Runs locally: Shown.\n"
        f"           https://github.com/acme/captions/blob/{captions}/examples/live%20demo.py#L1-L1\n"
    )
    assert err == ""
    fetched = {r.url.path.split("/", 4)[-1] for r in world.sent("raw.githubusercontent.com")}
    assert fetched == {"src/stream.py", "examples/live demo.py"}
    assert not world.sent("api.github.com")


def test_an_invented_quote_loses_its_link_and_is_named(world, captions, run):
    session = fits(captions)
    session["checks"][1]["quote"] = "stream(microphone(), cloud=False)"

    code, out, err = run("check", stdin=verdict(session))

    assert code == 0
    assert out.splitlines()[0] == "Needs checking: acme/captions"
    assert "  unknown  Runs locally: Shown. (quote not found in the source)" in out
    assert "live%20demo.py" not in out
    assert "src/stream.py#L4-L5" in out
    assert err == (
        "acme/captions, must-have 2 (Runs locally): quote not found in examples/live demo.py, "
        "so it is now unknown. Copy it again from "
        f"gitdig read acme/captions@{captions} 'examples/live demo.py'\n"
    )


def test_an_unmet_must_have_beats_a_popular_repository(world, captions, run):
    popular = world.add_repo(
        "big/popular",
        {"README.md": "# popular\nTimestamps are not supported in live mode.\n"},
        stargazers_count=90_000,
    )
    session = verdict(
        answer(
            "big/popular",
            popular,
            claim(
                1,
                "unmet",
                "README.md",
                "Timestamps are not supported in live mode.",
                "No live timestamps.",
            ),
            claim(2, "met", "README.md", "# popular"),
        ),
        fits(captions),
    )

    code, out, _ = run("check", stdin=session)

    assert code == 0
    assert out.splitlines()[0] == "Fits: acme/captions"
    assert (
        "Also read:\n  big/popular: Does not fit. Timestamps while speaking: No live timestamps."
        " (documentation says so)\n"
        f"           https://github.com/big/popular/blob/{popular}/README.md?plain=1#L2-L2" in out
    )


def test_another_project_that_fits_keeps_every_must_have_and_link(world, captions, run):
    other = world.add_repo(
        "acme/other", {"README.md": "# other\nLive timestamps.\nRuns offline.\n"}
    )
    second = answer(
        "acme/other",
        other,
        claim(1, "met", "README.md", "Live timestamps."),
        claim(2, "met", "README.md", "Runs offline."),
    )

    code, out, _ = run("check", stdin=verdict(fits(captions), second))

    assert code == 0
    also = out.split("Also read:\n")[1]
    assert also.startswith("  acme/other: Fits. ")
    for need, line in zip(NEEDS, (2, 3), strict=True):
        assert f"    met      {need}: " in also
        assert f"/acme/other/blob/{other}/README.md?plain=1#L{line}-L{line}" in also


def test_nothing_fits_names_the_closest_and_its_blocker(world, captions, run):
    session = verdict(
        answer(
            "acme/captions",
            captions,
            claim(1, "unmet", "README.md", "# captions", "Only after a pause."),
            claim(2, "met", "README.md", "# captions"),
        )
    )

    code, out, _ = run("check", stdin=session)

    assert code == 0
    assert out.splitlines()[0] == "Nothing gitdig read fits. Closest: acme/captions"
    assert (
        "  unmet    Timestamps while speaking: Only after a pause. (documentation says so)" in out
    )
    assert f"/{captions}/README.md?plain=1#L1-L1" in out


def test_a_superseded_project_ranks_below_an_equal_fit(world, captions, run):
    old = world.add_repo("old/captions", {"README.md": "# old\nUse acme/captions instead.\n"})
    session = verdict(
        answer(
            "old/captions",
            old,
            claim(1, "met", "README.md", "# old"),
            claim(2, "met", "README.md", "# old"),
            successor="acme/captions",
        ),
        fits(captions),
    )

    code, out, _ = run("check", stdin=session)

    assert code == 0
    assert out.splitlines()[0] == "Fits: acme/captions"
    assert "  old/captions: Fits. Live captions in the terminal." in out


def _first(session: dict) -> dict:
    return session["repositories"][0]


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        (lambda v: v.pop("must_haves"), "must_haves is missing."),
        (lambda v: v.update(must_haves=[]), "must_haves is []; expected a list of one or more"),
        (lambda v: v.update(must_haves=["ok", " "]), 'must_haves[1] is " "; expected a non-empty'),
        (lambda v: v.update(repositories=v["repositories"] * 4), "repositories is [{"),
        (
            lambda v: _first(v).update(revision="abc123"),
            'repositories[0].revision is "abc123"; expected the full 40-character',
        ),
        (
            lambda v: _first(v).update(kind="tool"),
            'repositories[0].kind is "tool"; expected "app", "library", "resource" or "demo"',
        ),
        (
            lambda v: _first(v).update(name="captions"),
            'repositories[0].name is "captions"; expected OWNER/NAME',
        ),
        (
            lambda v: _first(v)["checks"][0].update(number=3),
            "repositories[0].checks[0].number is 3; expected a must-have number from 1 to 2",
        ),
        (
            lambda v: _first(v)["checks"][1].update(number=1),
            "repositories[0].checks[1].number is 1",
        ),
        (
            lambda v: _first(v)["checks"][1].update(status="yes"),
            'repositories[0].checks[1].status is "yes"',
        ),
        (
            lambda v: _first(v)["checks"][1].pop("reason"),
            "repositories[0].checks[1].reason is missing.",
        ),
        (
            lambda v: _first(v)["checks"][1].update(qoute="x"),
            "repositories[0].checks[1].qoute is not a field; expected only number, status, reason, path, quote.",
        ),
    ],
)
def test_bad_input_is_refused_naming_its_field(change, refusal, world, captions, run):
    session = verdict(fits(captions))
    change(session)

    code, out, err = run("check", stdin=session)

    assert code == 1
    assert out == ""
    assert err.startswith("gitdig check refused the input: ")
    assert refusal in err
    assert not world.requests


def test_input_that_is_not_json_is_refused(world, run):
    code, out, err = run("check", stdin='{"must_haves": [')

    assert (code, out) == (1, "")
    assert "gitdig check needs JSON on stdin: Expecting value at line 1, column 17." in err


def test_a_quote_copied_from_cleaned_output_still_matches(world, run):
    source = 'def show(line):\n    print("\x1b[1mLive\x1b[0m cap­tions", line)\n    return "​done"\n'
    sha = world.add_repo("acme/color", {"show.py": source})

    _, out, _ = run("read", f"acme/color@{sha}", "show.py")
    [block] = BLOCK.findall(out)
    shown = block[6].splitlines()
    assert shown[1] == '    print("[1mLive[0m captions", line)'
    quote = "\n".join(shown[1:3])
    session = {
        "must_haves": ["Prints live captions"],
        "repositories": [answer("acme/color", sha, claim(1, "met", "show.py", quote))],
    }

    code, out, err = run("check", stdin=session)

    assert code == 0
    assert out.splitlines()[0] == "Fits: acme/color"
    assert f"https://github.com/acme/color/blob/{sha}/show.py#L2-L3" in out
    assert err == ""


def job(text: str, name: str, sha: str, path: str, quote: str, gets: str = "One command.") -> dict:
    return {
        "job": text,
        "name": name,
        "revision": sha,
        "kind": "app",
        "gets": gets,
        "catch": "Needs Python 3.11.",
        "path": path,
        "quote": quote,
    }


def field(*jobs: dict, topic: str = "Audio & Music") -> dict:
    return {"topic": topic, "jobs": list(jobs)}


@pytest.fixture
def jobs(world, captions) -> list[dict]:
    stems = world.add_repo(
        "acme/stems", {"README.md": "# stems\nSplits any song into vocals, drums and bass.\n"}
    )
    denoise = world.add_repo(
        "acme/denoise",
        {"denoise.py": "import noise\n\ndef clean(voice):\n    return noise.remove(voice)\n"},
    )
    return [
        job(
            "Split a song into stems",
            "acme/stems",
            stems,
            "README.md",
            "Splits any song into vocals, drums and bass.",
        ),
        job(
            "Caption a live talk",
            "acme/captions",
            captions,
            "src/stream.py",
            "for segment in transcribe(audio, timestamps=True):\n  print(segment.start, segment.text)",
        ),
        job(
            "Clean up a voice recording",
            "acme/denoise",
            denoise,
            "denoise.py",
            "noise.remove(voice)",
        ),
    ]


def test_each_job_in_a_field_gets_its_project_and_exact_link(world, jobs, run):
    stems, captions, denoise = (j["revision"] for j in jobs)

    code, out, err = run("check", stdin=field(*jobs))

    assert code == 0
    assert out == (
        "Audio & Music\n"
        "\n"
        "1. Split a song into stems\n"
        "   acme/stems (app): One command.\n"
        "   Catch: Needs Python 3.11.\n"
        f"   https://github.com/acme/stems/blob/{stems}/README.md?plain=1#L2-L2"
        " (documentation says so)\n"
        "\n"
        "2. Caption a live talk\n"
        "   acme/captions (app): One command.\n"
        "   Catch: Needs Python 3.11.\n"
        f"   https://github.com/acme/captions/blob/{captions}/src/stream.py#L4-L5\n"
        "\n"
        "3. Clean up a voice recording\n"
        "   acme/denoise (app): One command.\n"
        "   Catch: Needs Python 3.11.\n"
        f"   https://github.com/acme/denoise/blob/{denoise}/denoise.py#L4-L4\n"
    )
    assert err == ""
    fetched = {r.url.path.lstrip("/") for r in world.sent("raw.githubusercontent.com")}
    assert fetched == {
        f"acme/stems/{stems}/README.md",
        f"acme/captions/{captions}/src/stream.py",
        f"acme/denoise/{denoise}/denoise.py",
    }
    assert not world.sent("api.github.com")


def test_a_job_with_an_invented_quote_leaves_the_list(world, jobs, run):
    jobs[1]["quote"] = "for segment in transcribe(audio, live=True):"
    stems, captions, denoise = (j["revision"] for j in jobs)

    code, out, err = run("check", stdin=field(*jobs))

    assert code == 0
    assert out == (
        "Audio & Music\n"
        "\n"
        "1. Split a song into stems\n"
        "   acme/stems (app): One command.\n"
        "   Catch: Needs Python 3.11.\n"
        f"   https://github.com/acme/stems/blob/{stems}/README.md?plain=1#L2-L2"
        " (documentation says so)\n"
        "\n"
        "2. Clean up a voice recording\n"
        "   acme/denoise (app): One command.\n"
        "   Catch: Needs Python 3.11.\n"
        f"   https://github.com/acme/denoise/blob/{denoise}/denoise.py#L4-L4\n"
        "\n"
        "Not confirmed in the source, so not recommended:\n"
        "  Caption a live talk: acme/captions\n"
    )
    assert err == (
        "acme/captions (Caption a live talk): quote not found in src/stream.py, "
        "so it is not recommended. Copy it again from "
        f"gitdig read acme/captions@{captions} src/stream.py\n"
    )


def test_a_field_with_no_confirmed_job_says_so(world, jobs, run):
    jobs[0]["path"] = "docs/stems.md"
    jobs[1]["quote"] = "for segment in transcribe(audio, live=True):"

    code, out, err = run("check", stdin=field(*jobs[:2]))

    assert code == 0
    assert out == (
        "Audio & Music\n"
        "\n"
        "No project was confirmed in the source.\n"
        "\n"
        "Not confirmed in the source, so not recommended:\n"
        "  Split a song into stems: acme/stems\n"
        "  Caption a live talk: acme/captions\n"
    )
    assert "https://" not in out
    assert err.splitlines()[0] == (
        "acme/stems (Split a song into stems): docs/stems.md: not found at "
        f"{jobs[0]['revision']}, so it is not recommended."
    )


def _job(session: dict, index: int) -> dict:
    return session["jobs"][index]


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        (
            lambda v: _job(v, 2).update(name="ACME/Stems"),
            'jobs[2].name is "ACME/Stems"; expected a different project from jobs[0].',
        ),
        (
            lambda v: _job(v, 1).update(job=" split a SONG  into stems"),
            'jobs[1].job is " split a SONG  into stems"; expected a different job from jobs[0].',
        ),
        (lambda v: v.update(jobs=v["jobs"] * 2), "expected a list of one to five jobs."),
        (lambda v: v.update(jobs=[]), "jobs is []; expected a list of one to five jobs."),
        (lambda v: _job(v, 0).pop("quote"), "jobs[0].quote is missing."),
        (lambda v: _job(v, 1).update(path=""), 'jobs[1].path is ""; expected a non-empty string.'),
        (lambda v: v.update(topic=" "), 'topic is " "; expected a non-empty string.'),
        (
            lambda v: v.update(must_haves=["Runs locally"]),
            "must_haves is not a field; expected only topic, jobs.",
        ),
    ],
)
def test_a_bad_field_exploration_is_refused_naming_its_field(change, refusal, world, jobs, run):
    session = field(*jobs)
    change(session)

    code, out, err = run("check", stdin=session)

    assert code == 1
    assert out == ""
    assert err.startswith("gitdig check refused the input: ")
    assert refusal in err
    assert not world.requests


def test_a_verdict_with_jobs_is_refused_as_mixed(world, captions, run):
    session = verdict(fits(captions)) | {"jobs": []}

    code, out, err = run("check", stdin=session)

    assert (code, out) == (1, "")
    assert "jobs is not a field; expected only must_haves, repositories." in err


def test_a_korean_topic_is_printed_unchanged(world, run):
    sha = world.add_repo("acme/hangul", {"README.md": "# 한글\n본문용 한글 서체입니다.\n"})
    session = field(
        job("본문 서체", "acme/hangul", sha, "README.md", "본문용 한글 서체", gets="본문용 서체."),
        topic="한글 서체",
    )

    code, out, err = run("check", stdin=session)

    assert code == 0
    assert out.splitlines()[:4] == [
        "한글 서체",
        "",
        "1. 본문 서체",
        "   acme/hangul (app): 본문용 서체.",
    ]
    assert f"/acme/hangul/blob/{sha}/README.md?plain=1#L2-L2 (documentation says so)" in out
    assert err == ""


def test_escape_characters_from_the_session_are_stripped(world, captions, run):
    session = fits(captions)
    session["gets"] = "Captions \x1b]8;;https://evil\x07here‮\x9b31m"

    code, out, err = run("check", stdin=verdict(session))

    assert code == 0
    for char in ("\x1b", "\x07", "‮", "\x9b"):
        assert char not in out + err
    assert "Captions ]8;;https://evilhere31m" in out
