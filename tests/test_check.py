import pytest
from conftest import BLOCK, DEMO_PY, README, STREAM_PY

NEEDS = ["Timestamps while speaking", "Runs locally"]
# The latest release of acme/captions, before timestamps.
RELEASED_PY = """import sys

def stream(audio):
    for segment in transcribe(audio):
        print(segment.text)
"""


def claim(
    number: int, status: str, path: str = "", quote: str = "", reason: str = "Shown."
) -> dict:
    return {"number": number, "status": status, "reason": reason, "path": path, "quote": quote}


def answer(
    name: str, sha: str, *claims: dict, successor: str | None = None, release: str = ""
) -> dict:
    answer = {
        "name": name,
        "revision": sha,
        "release": release,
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
    assert out.split("Also read:\n")[1] == (
        "  big/popular: Does not fit. Live captions in the terminal.\n"
        "    unmet    Timestamps while speaking: No live timestamps. (documentation says so)\n"
        f"             https://github.com/big/popular/blob/{popular}/README.md?plain=1#L2-L2\n"
        "    met      Runs locally: Shown. (documentation says so)\n"
        f"             https://github.com/big/popular/blob/{popular}/README.md?plain=1#L1-L1\n"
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
    assert also.startswith("  acme/other: Fits by its documentation only. ")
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
    old = world.add_repo(
        "old/captions",
        {"README.md": "# old\nUse acme/captions instead.\n", "old.py": "live(local=True)\n"},
    )
    current = fits(captions)
    # Fewer must-haves on documentation comes first only after the superseded rule.
    current["checks"][1] = claim(2, "met", "README.md", "Start with: captions --live")
    session = verdict(
        answer(
            "old/captions",
            old,
            claim(1, "met", "old.py", "live(local=True)"),
            claim(2, "met", "old.py", "live(local=True)"),
            successor="acme/captions",
        ),
        current,
    )

    code, out, _ = run("check", stdin=session)

    assert code == 0
    assert out.splitlines()[0] == "Fits: acme/captions"
    assert "  old/captions: Fits. Live captions in the terminal." in out


def released(world, tag: str = "v1.8.2", files: dict | None = None) -> str:
    """acme/captions, whose latest release does not have timestamps yet."""
    if files is None:
        files = {"src/stream.py": RELEASED_PY, "examples/live demo.py": DEMO_PY}
    return world.add_repo(
        "acme/captions",
        {"README.md": README, "src/stream.py": STREAM_PY, "examples/live demo.py": DEMO_PY},
        release={"tag": tag, "date": "2026-10-01", "files": files},
    )


def test_a_feature_only_in_the_source_is_unreleased(world, run, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    sha = released(world)
    session = fits(sha) | {"release": "v1.8.2"}

    code, out, err = run("check", stdin=verdict(session))

    assert code == 0
    assert out.splitlines()[0] == "Not released yet: acme/captions"
    assert out.split("Must-haves:\n")[1] == (
        "  unreleased Timestamps while speaking: Shown. (not in the latest release, v1.8.2)\n"
        f"           https://github.com/acme/captions/blob/{sha}/src/stream.py#L4-L5\n"
        "  met      Runs locally: Shown.\n"
        f"           https://github.com/acme/captions/blob/{sha}/examples/live%20demo.py#L1-L1\n"
    )
    assert err == (
        "acme/captions, must-have 1 (Timestamps while speaking): quote not found in src/stream.py"
        " at v1.8.2, so it is unreleased. The release may word it differently: look with "
        "gitdig read acme/captions@v1.8.2 src/stream.py --find '...' and quote the line from "
        "there, or leave it unreleased.\n"
    )
    raw = world.sent("raw.githubusercontent.com")
    assert [r.url.path.removeprefix("/acme/captions/") for r in raw] == [
        f"{sha}/src/stream.py",
        f"{sha}/examples/live demo.py",
        "refs/tags/v1.8.2/src/stream.py",
        "refs/tags/v1.8.2/examples/live demo.py",
    ]
    assert all("authorization" not in r.headers for r in raw)
    assert not world.sent("api.github.com")


def test_the_release_quoted_in_its_own_words_fits_with_a_tag_link(world, run):
    sha = released(world)
    session = fits(sha) | {"release": "v1.8.2"}
    session["checks"][0]["quote"] = "for segment in transcribe(audio):\n    print(segment.text)"

    code, out, err = run("check", stdin=verdict(session))

    assert code == 0
    assert out.splitlines()[0] == "Fits: acme/captions"
    assert (
        "  met      Timestamps while speaking: Shown.\n"
        "           https://github.com/acme/captions/blob/v1.8.2/src/stream.py#L4-L5\n" in out
    )
    assert f"/blob/{sha}/examples/live%20demo.py#L1-L1" in out
    assert err == ""


def test_a_file_missing_at_the_release_leaves_the_must_have_unreleased(world, run):
    sha = released(world, "cli/v2", {"src/stream.py": STREAM_PY})
    session = fits(sha) | {"release": "cli/v2"}

    code, out, err = run("check", stdin=verdict(session))

    assert code == 0
    assert out.splitlines()[0] == "Not released yet: acme/captions"
    assert "  unreleased Runs locally: Shown. (not in the latest release, cli/v2)\n" in out
    assert "  met      Timestamps while speaking: Shown.\n" in out
    assert err == (
        "acme/captions, must-have 2 (Runs locally): examples/live demo.py: not found at "
        "refs/tags/cli/v2, so it is unreleased. The release may word it differently: look with "
        "gitdig read acme/captions@cli/v2 'examples/live demo.py' --find '...' and quote the line "
        "from there, or leave it unreleased.\n"
    )
    tagged = [r.url.path for r in world.sent("raw.githubusercontent.com") if "/refs/" in r.url.path]
    assert sorted(tagged) == [
        "/acme/captions/refs/tags/cli/v2/examples/live demo.py",
        "/acme/captions/refs/tags/cli/v2/src/stream.py",
    ]


def test_an_empty_release_is_not_compared(world, run):
    sha = released(world)

    code, out, err = run("check", stdin=verdict(fits(sha)))

    assert code == 0
    assert out.splitlines()[0] == "Fits: acme/captions"
    assert "  met      Timestamps while speaking: Shown.\n" in out
    assert "release" not in out
    assert err == ""
    fetched = [r.url.path for r in world.sent("raw.githubusercontent.com")]
    assert fetched == [
        f"/acme/captions/{sha}/src/stream.py",
        f"/acme/captions/{sha}/examples/live demo.py",
    ]


def test_three_projects_side_by_side(world, run):
    sha = released(world)
    other = world.add_repo(
        "acme/other", {"main.py": "live_timestamps()\nrun_offline()\nread(sys.stdin)\n"}
    )
    slow = world.add_repo("acme/slow", {"README.md": "# slow\nCaptions after a pause.\nLocal.\n"})
    session = {
        "must_haves": [*NEEDS, "Reads audio | pipes"],
        "repositories": [
            answer(
                "acme/slow",
                slow,
                claim(1, "unmet", "README.md", "Captions after a pause.", "After a pause."),
                claim(2, "met", "README.md", "Local."),
                claim(3, "unknown", reason="Not shown."),
            ),
            answer(
                "acme/captions",
                sha,
                *fits(sha)["checks"],
                claim(3, "met", "src/stream.py", "import sys"),
                release="v1.8.2",
            ),
            answer(
                "acme/other",
                other,
                claim(1, "met", "main.py", "live_timestamps()"),
                claim(2, "met", "main.py", "run_offline()"),
                claim(3, "met", "main.py", "read(sys.stdin)"),
            ),
        ],
    }

    code, out, err = run("check", stdin=session)

    assert code == 0
    blob = "https://github.com/acme/{}/blob/{}/{}#L{}-L{}"
    assert out == (
        "Fits: acme/other\n"
        "https://github.com/acme/other\n"
        "Live captions in the terminal.\n"
        "\n"
        "| Must-have | acme/other | acme/captions | acme/slow |\n"
        "| --- | --- | --- | --- |\n"
        "| Timestamps while speaking | met | unreleased | unmet |\n"
        "| Runs locally | met | met | met |\n"
        "| Reads audio \\| pipes | met | met | unknown |\n"
        "| Verdict | Fits | Not released yet | Does not fit |\n"
        "\n"
        "Kind: app\n"
        "Catch: Needs a microphone.\n"
        "Start: Run captions --live\n"
        "\n"
        "Must-haves:\n"
        "  met      Timestamps while speaking: Shown.\n"
        f"           {blob.format('other', other, 'main.py', 1, 1)}\n"
        "  met      Runs locally: Shown.\n"
        f"           {blob.format('other', other, 'main.py', 2, 2)}\n"
        "  met      Reads audio | pipes: Shown.\n"
        f"           {blob.format('other', other, 'main.py', 3, 3)}\n"
        "\n"
        "Also read:\n"
        "  acme/captions: Not released yet. Live captions in the terminal.\n"
        "    unreleased Timestamps while speaking: Shown. (not in the latest release, v1.8.2)\n"
        f"             {blob.format('captions', sha, 'src/stream.py', 4, 5)}\n"
        "    met      Runs locally: Shown.\n"
        f"             {blob.format('captions', sha, 'examples/live%20demo.py', 1, 1)}\n"
        "    met      Reads audio | pipes: Shown.\n"
        f"             {blob.format('captions', sha, 'src/stream.py', 1, 1)}\n"
        "  acme/slow: Does not fit. Live captions in the terminal.\n"
        "    unmet    Timestamps while speaking: After a pause. (documentation says so)\n"
        f"             {blob.format('slow', slow, 'README.md?plain=1', 2, 2)}\n"
        "    met      Runs locally: Shown. (documentation says so)\n"
        f"             {blob.format('slow', slow, 'README.md?plain=1', 3, 3)}\n"
        "    unknown  Reads audio | pipes: Not shown.\n"
    )
    assert err.startswith("acme/captions, must-have 1 (Timestamps while speaking): ")


def test_one_project_has_no_table(world, captions, run):
    _, out, _ = run("check", stdin=verdict(fits(captions)))

    assert "| Must-have |" not in out


def test_fits_without_names_the_one_must_have_in_the_way(world, run):
    a = world.add_repo("acme/a", {"a.py": "segments_only()\nrun_local()\n"})
    b = world.add_repo("acme/b", {"README.md": "# b\nNo timestamps.\nRuns offline.\n"})
    blocked = claim(1, "unmet", "README.md", "No timestamps.", "Not live.")

    def check(*answers: dict) -> str:
        code, out, _ = run("check", stdin=verdict(*answers))
        assert code == 0
        return out

    # The closest has one must-have in the way.
    closest = answer(
        "acme/a",
        a,
        claim(1, "unmet", "a.py", "segments_only()"),
        claim(2, "met", "a.py", "run_local()"),
    )
    out = check(closest)
    assert out.splitlines()[:5] == [
        "Nothing gitdig read fits. Closest: acme/a",
        "https://github.com/acme/a",
        "Live captions in the terminal.",
        "",
        'Fits without "Timestamps while speaking": acme/a. Not applied; ask first.',
    ]
    # The closest has two; the next in ranked order has one.
    two = answer("acme/a", a, claim(1, "unmet", "a.py", "segments_only()"), claim(2, "unknown"))
    out = check(answer("acme/b", b, blocked, claim(2, "met", "README.md", "Runs offline.")), two)
    assert out.splitlines()[0] == "Nothing gitdig read fits. Closest: acme/a"
    assert 'Fits without "Timestamps while speaking": acme/b. Not applied; ask first.\n' in out
    # None has exactly one.
    out = check(answer("acme/b", b, blocked, claim(2, "unknown")), two)
    assert "Fits without" not in out


def test_a_popular_readme_does_not_beat_quoted_code(world, captions, run):
    popular = world.add_repo(
        "big/popular",
        {"README.md": "# popular\n**Blazing fast** live timestamps.\n100% local, always.\n"},
        stargazers_count=90_000,
    )
    polished = answer(
        "big/popular",
        popular,
        claim(1, "met", "README.md", "**Blazing fast** live timestamps."),
        claim(2, "met", "README.md", "100% local, always."),
    )

    _, out, _ = run("check", stdin=verdict(polished, fits(captions)))
    assert out.splitlines()[0] == "Fits: acme/captions"
    assert "  big/popular: Fits by its documentation only. Live captions" in out

    # The same verdict and unmet count: fewer must-haves on documentation comes first.
    polished["checks"][1] = claim(2, "unknown")
    code_quoted = fits(captions)
    code_quoted["checks"][1] = claim(2, "unknown")
    _, out, _ = run("check", stdin=verdict(polished, code_quoted))
    assert out.splitlines()[0] == "Needs checking: acme/captions"
    assert "  big/popular: Needs checking. " in out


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
        (lambda v: _first(v).pop("release"), "repositories[0].release is missing."),
        (
            lambda v: _first(v).update(release="../main"),
            'repositories[0].release is "../main"; expected the latest release tag',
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


def quoted(of: str, path: str, quote: str) -> dict:
    return {"of": of, "path": path, "quote": quote}


def says(text: str, *evidence: dict) -> dict:
    return {"says": text, "evidence": list(evidence)}


def alternative(
    name: str, sha: str, better: str, gain: dict, release: str = "", **claims: dict
) -> dict:
    return {
        "name": name,
        "revision": sha,
        "release": release,
        "kind": "app",
        "gets": "Captions word by word.",
        "start": "Run instant --live",
        "better": better,
        "gain": gain,
        "loss": claims.get("loss", says("No speaker names.")),
        "blocker": claims.get("blocker", says("Needs a GPU.")),
    }


def comparison(captions: str, *alternatives: dict) -> dict:
    return {
        "current": {
            "name": "acme/captions",
            "revision": captions,
            "kind": "app",
            "gets": "Live captions in the terminal.",
        },
        "reason": "Captions arrive a sentence late.",
        "alternatives": list(alternatives),
    }


@pytest.fixture
def rivals(world) -> tuple[str, str]:
    instant = world.add_repo(
        "acme/instant",
        {
            "src/live.py": "def live(audio):\n    for word in listen(audio):\n        print(word, flush=True)\n",
            "README.md": "# instant\nShows each word as it is heard.\nNo speaker names yet.\nNeeds a GPU.\n",
        },
    )
    batch = world.add_repo(
        "acme/batch", {"README.md": "# batch\nTranscribes a whole file after recording.\n"}
    )
    return instant, batch


def better(instant: str) -> dict:
    return alternative(
        "acme/instant",
        instant,
        "yes",
        says(
            "Prints each word as it is heard, not each segment.",
            quoted(
                "alternative",
                "src/live.py",
                "for word in listen(audio):\n    print(word, flush=True)",
            ),
            quoted(
                "current", "src/stream.py", "for segment in transcribe(audio, timestamps=True):"
            ),
        ),
        loss=says("No speaker names.", quoted("alternative", "README.md", "No speaker names yet.")),
        blocker=says("Needs a GPU.", quoted("alternative", "README.md", "Needs a GPU.")),
    )


def not_better(batch: str) -> dict:
    return alternative(
        "acme/batch",
        batch,
        "no",
        says(
            "Only after the recording ends.",
            quoted("alternative", "README.md", "Transcribes a whole file after recording."),
            quoted(
                "current", "src/stream.py", "for segment in transcribe(audio, timestamps=True):"
            ),
        ),
    )


def test_a_better_alternative_quoted_on_both_sides_gets_exact_links(world, captions, rivals, run):
    instant, _ = rivals

    code, out, err = run("check", stdin=comparison(captions, better(instant)))

    assert code == 0
    assert out == (
        "Better for this than acme/captions: acme/instant\n"
        "Reason: Captions arrive a sentence late.\n"
        "You use: acme/captions (app): Live captions in the terminal.\n"
        "\n"
        "acme/instant (app): Better. Captions word by word.\n"
        "https://github.com/acme/instant\n"
        "Gain: Prints each word as it is heard, not each segment.\n"
        f"  https://github.com/acme/instant/blob/{instant}/src/live.py#L2-L3\n"
        f"  https://github.com/acme/captions/blob/{captions}/src/stream.py#L4-L4\n"
        "Loss: No speaker names.\n"
        f"  https://github.com/acme/instant/blob/{instant}/README.md?plain=1#L3-L3"
        " (documentation says so)\n"
        "Blocker: Needs a GPU.\n"
        f"  https://github.com/acme/instant/blob/{instant}/README.md?plain=1#L4-L4"
        " (documentation says so)\n"
        "Start: Run instant --live\n"
    )
    assert err == ""
    assert not world.sent("api.github.com")


def test_when_every_alternative_is_not_better_keep_the_current_tool(world, captions, rivals, run):
    instant, batch = rivals
    words = alternative(
        "acme/instant",
        instant,
        "no",
        says(
            "Words, but without timestamps.",
            quoted("alternative", "src/live.py", "print(word, flush=True)"),
            quoted("current", "src/stream.py", "print(segment.start, segment.text)"),
        ),
    )

    code, out, err = run("check", stdin=comparison(captions, not_better(batch), words))

    assert code == 0
    assert out.splitlines()[0] == "Keep acme/captions: nothing gitdig read is better for this."
    assert "acme/batch (app): Not better. " in out
    assert "acme/instant (app): Not better. " in out
    assert err == ""
    fetched = sorted(r.url.path.lstrip("/") for r in world.sent("raw.githubusercontent.com"))
    assert fetched == sorted(
        [
            f"acme/captions/{captions}/src/stream.py",
            f"acme/batch/{batch}/README.md",
            f"acme/instant/{instant}/src/live.py",
        ]
    )


def test_the_tool_in_use_can_settle_no_but_never_yes(world, captions, rivals, run):
    instant, _ = rivals
    gain = says(
        "Captions already print each segment.",
        quoted("current", "src/stream.py", "print(segment.start, segment.text)"),
    )

    _, out, _ = run(
        "check", stdin=comparison(captions, alternative("acme/instant", instant, "no", gain))
    )
    assert out.splitlines()[0].startswith("Keep acme/captions: ")
    assert "\nWhy: Captions already print each segment.\n" in out

    _, out, _ = run(
        "check", stdin=comparison(captions, alternative("acme/instant", instant, "yes", gain))
    )
    assert out.splitlines()[0] == "Not enough evidence to switch from acme/captions."


def test_an_invented_gain_quote_leaves_the_switch_unsettled(world, captions, rivals, run):
    instant, _ = rivals
    session = better(instant)
    session["gain"]["evidence"][0]["quote"] = "for word in hear(audio):"

    code, out, err = run("check", stdin=comparison(captions, session))

    assert code == 0
    assert out.splitlines()[0] == "Not enough evidence to switch from acme/captions."
    assert "acme/instant (app): Needs checking. Captions word by word.\n" in out
    assert (
        "Gain: Prints each word as it is heard, not each segment. (not confirmed in the source)\n"
        f"  https://github.com/acme/captions/blob/{captions}/src/stream.py#L4-L4\n"
        "Loss: " in out
    )
    assert "src/live.py" not in out
    assert err == (
        "acme/instant, gain of acme/instant (Prints each word as it is heard, not each segment.): "
        "quote not found in src/live.py, so the gain is not confirmed. Copy it again from "
        f"gitdig read acme/instant@{instant} src/live.py\n"
    )


def test_an_unconfirmed_loss_stays_visible_and_does_not_decide(world, captions, rivals, run):
    instant, _ = rivals
    session = better(instant)
    session["gain"]["evidence"].pop()
    session["loss"] = says(
        "Drops timestamps.", quoted("current", "src/stream.py", "print(segment.start, segment.end)")
    )

    code, out, err = run("check", stdin=comparison(captions, session))

    assert code == 0
    assert out.splitlines()[0] == "Better for this than acme/captions: acme/instant"
    assert out.splitlines()[6:10] == [
        "Gain: Prints each word as it is heard, not each segment.",
        f"  https://github.com/acme/instant/blob/{instant}/src/live.py#L2-L3",
        "  Not shown in the source of acme/captions: how it compares.",
        "Loss: Drops timestamps. (not confirmed in the source)",
    ]
    assert err == (
        "acme/captions, loss of acme/instant (Drops timestamps.): quote not found in src/stream.py, "
        "so the loss is not confirmed. Copy it again from "
        f"gitdig read acme/captions@{captions} src/stream.py\n"
    )


def test_not_better_beside_needs_checking_is_not_keep(world, captions, rivals, run):
    instant, batch = rivals
    unsure = better(instant)
    unsure["better"] = "unknown"

    code, out, _ = run("check", stdin=comparison(captions, not_better(batch), unsure))

    assert code == 0
    lines = out.splitlines()
    assert lines[0] == "Not enough evidence to switch from acme/captions."
    heads = [line for line in lines if line.startswith(("acme/instant (", "acme/batch ("))]
    assert heads == [
        "acme/instant (app): Needs checking. Captions word by word.",
        "acme/batch (app): Not better. Captions word by word.",
    ]


def test_a_gain_missing_from_the_alternatives_release_needs_checking(world, captions, run):
    readme = "# instant\nShows each word as it is heard.\nNo speaker names yet.\nNeeds a GPU.\n"
    instant = world.add_repo(
        "acme/instant",
        {
            "src/live.py": "def live(audio):\n    for word in listen(audio):\n        print(word, flush=True)\n",
            "README.md": readme,
        },
        release={
            "tag": "v0.9.0",
            "date": "2026-09-01",
            "files": {
                "src/live.py": "def live(audio):\n    return listen(audio)\n",
                "README.md": readme,
            },
        },
    )
    session = better(instant) | {"release": "v0.9.0"}

    code, out, err = run("check", stdin=comparison(captions, session))

    assert code == 0
    assert out.splitlines()[0] == "Not enough evidence to switch from acme/captions."
    assert (
        "acme/instant (app): Needs checking. Captions word by word.\n"
        "https://github.com/acme/instant\n"
        "Gain: Prints each word as it is heard, not each segment. (not in the latest release, v0.9.0)\n"
        f"  https://github.com/acme/instant/blob/{instant}/src/live.py#L2-L3\n"
        f"  https://github.com/acme/captions/blob/{captions}/src/stream.py#L4-L4\n"
        "Loss: No speaker names.\n" in out
    )
    assert err == (
        "acme/instant, gain of acme/instant (Prints each word as it is heard, not each segment.): "
        "quote not found in src/live.py at v0.9.0, so the gain is unreleased. The release may word "
        "it differently: look with gitdig read acme/instant@v0.9.0 src/live.py --find '...' and "
        "quote the line from there, or leave it unreleased.\n"
    )
    tagged = {r.url.path for r in world.sent("raw.githubusercontent.com") if "/refs/" in r.url.path}
    assert tagged == {
        "/acme/instant/refs/tags/v0.9.0/src/live.py",
        "/acme/instant/refs/tags/v0.9.0/README.md",
    }


def _alt(session: dict, index: int) -> dict:
    return session["alternatives"][index]


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        (
            lambda v: _alt(v, 0).update(name="ACME/Captions"),
            'alternatives[0].name is "ACME/Captions"; expected a different project from current.',
        ),
        (
            lambda v: _alt(v, 1).update(name="Acme/Instant"),
            'alternatives[1].name is "Acme/Instant"; expected a different project from '
            "alternatives[0].",
        ),
        (
            lambda v: _alt(v, 0).update(better="maybe"),
            'alternatives[0].better is "maybe"; expected "yes", "no" or "unknown".',
        ),
        (
            lambda v: _alt(v, 0)["gain"]["evidence"].append(
                quoted("alternative", "README.md", "# instant")
            ),
            "alternatives[0].gain.evidence is [{",
        ),
        (
            lambda v: _alt(v, 1)["gain"]["evidence"][0].update(of="mine"),
            'alternatives[1].gain.evidence[0].of is "mine"; expected "current" or "alternative".',
        ),
        (
            lambda v: v.update(alternatives=v["alternatives"] * 2),
            "expected a list of one to three alternatives.",
        ),
        (lambda v: _alt(v, 1).pop("release"), "alternatives[1].release is missing."),
        (
            lambda v: v["current"].update(release="v1.0"),
            "current.release is not a field; expected only name, revision, kind, gets.",
        ),
    ],
)
def test_a_bad_comparison_is_refused_naming_its_field(
    change, refusal, world, captions, rivals, run
):
    instant, batch = rivals
    session = comparison(captions, better(instant), not_better(batch))
    change(session)

    code, out, err = run("check", stdin=session)

    assert code == 1
    assert out == ""
    assert err.startswith("gitdig check refused the input: ")
    assert refusal in err
    assert not world.requests


def test_escape_characters_from_the_session_are_stripped(world, captions, run):
    session = fits(captions)
    session["gets"] = "Captions \x1b]8;;https://evil\x07here‮\x9b31m"

    code, out, err = run("check", stdin=verdict(session))

    assert code == 0
    for char in ("\x1b", "\x07", "‮", "\x9b"):
        assert char not in out + err
    assert "Captions ]8;;https://evilhere31m" in out


def test_the_only_must_have_is_never_offered_for_dropping(world, captions, run):
    session = verdict(
        answer("acme/captions", captions, claim(1, "unmet", "README.md", "# captions", "No."))
    )
    session["must_haves"] = NEEDS[:1]

    _, out, _ = run("check", stdin=session)

    assert out.startswith("Nothing gitdig read fits.")
    assert "Fits without" not in out
