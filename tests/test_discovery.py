from conftest import check, verdict

from gitdig.chatgpt import USAGE_URL
from gitdig.github import PATH_LIST_LIMIT, path_list

NEED = "Can I get timestamped captions while someone is still talking?"


def test_need_becomes_one_verdict_with_exact_links(scenario, record, run):
    sha = scenario.repos["acme/captions"]["sha"]

    code, out, err = run(NEED)

    assert code == 0
    assert out.splitlines()[0] == "Fits: acme/captions"
    assert f"https://github.com/acme/captions/blob/{sha}/src/stream.py#L4-L5" in out
    assert f"https://github.com/acme/captions/blob/{sha}/examples/live%20demo.py#L1-L1" in out
    assert "Using ChatGPT plan · GPT Test" in err
    assert "Searching GitHub: live captions timestamps" in err
    assert "Reading acme/captions" in err
    [search] = scenario.sent("api.github.com", "/search/")
    assert search.url.params["q"] == "live captions timestamps is:public"
    fetched = {r.url.path.split("/", 4)[-1] for r in scenario.sent("raw.githubusercontent.com")}
    assert fetched == {"README.md", "src/stream.py", "examples/live demo.py"}


def test_invented_quote_loses_its_link_and_needs_checking(scenario, record, run):
    scenario.verdicts["acme/captions"]["checks"][1]["quote"] = "stream(microphone(), cloud=False)"

    code, out, _ = run(NEED)

    assert code == 0
    assert out.splitlines()[0] == "Needs checking: acme/captions"
    assert "unknown  Runs locally" in out
    assert "quote not found in the source" in out
    assert "live%20demo.py" not in out
    assert "src/stream.py#L4-L5" in out


def test_unmet_must_have_beats_a_popular_repository(scenario, record, run):
    scenario.add_repo(
        "big/popular",
        {"README.md": "# popular\nTimestamps are not supported in live mode.\n"},
        stargazers_count=90_000,
    )
    scenario.answers["pick"] = {"repositories": ["big/popular", "acme/captions"]}
    scenario.verdicts["big/popular"] = verdict(
        check(
            1,
            "unmet",
            "README.md",
            "Timestamps are not supported in live mode.",
            "No live timestamps.",
        ),
        check(2, "met", "README.md", "# popular"),
    )

    code, out, _ = run(NEED)

    assert code == 0
    assert out.splitlines()[0] == "Fits: acme/captions"
    assert "big/popular: Does not fit. Timestamps while speaking: No live timestamps." in out


def test_superseded_project_ranks_below_an_equal_fit(scenario, record, run):
    scenario.add_repo("old/captions", {"README.md": "# old\nUse acme/captions instead.\n"})
    scenario.answers["pick"] = {"repositories": ["old/captions", "acme/captions"]}
    scenario.verdicts["old/captions"] = verdict(
        check(1, "met", "README.md", "# old"),
        check(2, "met", "README.md", "# old"),
        successor="acme/captions",
    )

    code, out, _ = run(NEED)

    assert code == 0
    assert out.splitlines()[0] == "Fits: acme/captions"
    assert "old/captions: Fits." in out


def test_private_results_never_reach_the_model(scenario, record, run):
    scenario.add_repo("acme/secret-captions", {"README.md": "internal"}, private=True)
    scenario.answers["pick"] = {"repositories": ["acme/secret-captions", "acme/captions"]}

    code, _, _ = run(NEED)

    assert code == 0
    assert all("secret" not in str(body) for body in scenario.model_requests())
    assert not [r for r in scenario.requests if "secret" in str(r.url)]
    assert all(
        r.url.params["q"].endswith(" is:public")
        for r in scenario.sent("api.github.com", "/search/")
    )


def test_plan_limit_mid_stream_is_not_an_empty_result(scenario, record, run):
    scenario.answers["plan"] = [
        {"type": "response.created", "response": {"id": "resp_1"}},
        {"type": "response.output_text.delta", "delta": '{"language": "Eng'},
        {
            "type": "response.failed",
            "response": {"error": {"code": "subscription_sharing_usage_limit_exceeded"}},
        },
    ]

    code, out, err = run(NEED)

    assert code == 1
    assert out == ""
    assert "ChatGPT plan limit reached" in err
    assert USAGE_URL in err
    assert not scenario.sent("api.github.com")


def test_nothing_fits_names_the_closest_and_its_blocker(scenario, record, run):
    scenario.verdicts["acme/captions"] = verdict(
        check(1, "unmet", "README.md", "# captions", "Only after a pause."),
        check(2, "met", "README.md", "# captions"),
    )

    code, out, _ = run(NEED)

    assert code == 0
    assert out.splitlines()[0] == "Nothing gitdig read fits. Closest: acme/captions"
    assert "unmet    Timestamps while speaking: Only after a pause." in out
    assert "/README.md?plain=1#L1-L1" in out


def test_no_repositories_found(scenario, record, run):
    scenario.repos.clear()

    code, out, err = run(NEED)

    assert code == 0
    assert out.startswith("No public repositories matched these searches:")
    assert "live captions timestamps" in out
    assert "limit" not in err


def test_openai_api_key_is_never_sent(scenario, record, run, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-must-not-leave-this-machine")

    code, _, _ = run(NEED)

    assert code == 0
    for request in scenario.requests:
        assert "sk-must-not-leave" not in str(request.headers) + request.content.decode()
    openai = scenario.sent("api.openai.com")
    assert openai
    assert {r.headers["authorization"] for r in openai} == {"Bearer access-1"}


def test_escape_characters_are_stripped(scenario, record, run):
    scenario.answers["plan"]["task"] = "Captions \x1b[2J now"
    scenario.verdicts["acme/captions"]["gets"] = "Captions \x1b]8;;https://evil\x07here‮\x9b31m"

    code, out, err = run(NEED)

    assert code == 0
    for char in ("\x1b", "\x07", "‮", "\x9b"):
        assert char not in out + err
    assert "Captions ]8;;https://evilhere31m" in out


def test_long_path_lists_collapse_deepest_directories_first():
    paths = [f"src/deep/nested/module_{n}/file_{m}.py" for n in range(300) for m in range(10)]
    paths += ["zzz/late.py", "README.md"]

    listing = path_list(paths)

    assert len(listing) <= PATH_LIST_LIMIT
    assert "zzz/late.py" in listing
    assert "README.md" in listing
    assert "src/deep/nested/module_0/ (10 files)" in listing
