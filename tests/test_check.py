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
            'repositories[0].kind is "tool"; expected "app", "library" or "demo"',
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


def test_escape_characters_from_the_session_are_stripped(world, captions, run):
    session = fits(captions)
    session["gets"] = "Captions \x1b]8;;https://evil\x07here‮\x9b31m"

    code, out, err = run("check", stdin=verdict(session))

    assert code == 0
    for char in ("\x1b", "\x07", "‮", "\x9b"):
        assert char not in out + err
    assert "Captions ]8;;https://evilhere31m" in out
