"""gitdig ask: a need answered start to finish by a fake local model, checked by gitdig check's code."""

import copy
import io
import json
import re
import shutil
import sys
from collections import namedtuple
from types import SimpleNamespace
from urllib.parse import unquote_plus

import httpx
import pytest
from conftest import LOOPBACK, chat, step

from gitdig import device, local

NEED = "Live captions with timestamps while someone is still talking, on my own computer"
MODEL = local.Model("test-model:8b", 5.0, 16, "2027-01-01", "Stand-in for tests.")
BIG = local.Model("big-model:32b", 25.0, 48, "2027-01-01", "A better stand-in that needs more.")
MAC = {"os": "macos", "version": "15.2", "chip": "arm64", "memory_gb": 32.0, "gpu": "apple"}
Usage = namedtuple("Usage", "total used free")
PLAN = {
    "language": "English",
    "task": "Live captions with timestamps",
    "must_haves": ["Timestamps while speaking", "Runs locally"],
    "queries": ["live captions"],
}
FILES = {
    "repositories": [{"name": "acme/captions", "files": ["src/stream.py", "examples/live demo.py"]}]
}
VERDICT = {
    "kind": "app",
    "gets": "Live captions in the terminal.",
    "catch": "Needs a microphone.",
    "start": "Run captions --live",
    "successor": "",
    "checks": [
        {
            "number": 1,
            "status": "met",
            "reason": "Shown.",
            "path": "src/stream.py",
            "quote": "for segment in transcribe(audio, timestamps=True):\n  print(segment.start, segment.text)",
        },
        {
            "number": 2,
            "status": "met",
            "reason": "Shown.",
            "path": "examples/live demo.py",
            "quote": "stream(microphone(), local=True)",
        },
    ],
}


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


@pytest.fixture
def machine(world, captions, monkeypatch):
    """This computer as an Apple silicon Mac with 32 GB of memory and 200 GB of free disk, MODEL
    installed, no terminal, and the model's answers about acme/captions."""
    for name in ("OLLAMA_HOST", "OLLAMA_MODELS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(local, "MODELS", (MODEL,))
    facts = dict(MAC)
    monkeypatch.setattr(device, "facts", lambda: dict(facts))
    disk = {"free": 200e9, "read": []}

    def usage(path):
        disk["read"].append(path)
        return Usage(0, 0, disk["free"])

    monkeypatch.setattr(shutil, "disk_usage", usage)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    world.ollama.installed = [MODEL.name]
    world.ollama.answers = {
        "plan": copy.deepcopy(PLAN),
        "pick": {"repositories": ["acme/captions"]},
        "files": copy.deepcopy(FILES),
        "acme/captions": copy.deepcopy(VERDICT),
    }
    return SimpleNamespace(facts=facts, disk=disk)


def chats(world) -> list[dict]:
    return [json.loads(request.content) for request in world.sent("127.0.0.1", "/api/chat")]


def test_a_need_becomes_a_checked_verdict_on_a_local_model(world, captions, machine, run):
    code, out, err = run("ask", NEED)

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
    assert "Using test-model:8b on this computer through Ollama." in err
    assert "Searching GitHub: live captions" in err
    [search] = world.sent("api.github.com", "/search/")
    assert search.url.params["q"] == "live captions is:public"
    bodies = chats(world)
    assert [step(body) for body in bodies] == ["plan", "pick", "files", "acme/captions"]
    for body in bodies:
        assert (body["model"], body["stream"], body["think"]) == (MODEL.name, False, False)
        assert body["options"] == {"num_ctx": 32768, "temperature": 0, "num_predict": 3000}
    system, user = (message["content"] for message in bodies[-1]["messages"])
    tag = re.search(r'<(data-[0-9a-f]{8}) file="src/stream\.py">\n', user)[1]
    assert f"<{tag} ...>" in system and "untrusted data" in system
    assert (
        f'<{tag} file="examples/live demo.py">\nstream(microphone(), local=True)\n</{tag}>' in user
    )
    assert captions not in json.dumps(bodies)  # The revision comes from what gitdig read.


def test_an_installed_model_is_not_pulled(world, machine, run, monkeypatch):
    plain = local.Model("plain", 5.0, 16, "2027-01-01", "Named without a tag.")
    monkeypatch.setattr(local, "MODELS", (plain,))
    world.ollama.installed = ["plain:latest"]
    world.ollama.answers["plan"] = lambda request: (
        chat(PLAN) if json.loads(request.content)["model"] == "plain" else httpx.Response(404)
    )

    code, _, _ = run("ask", NEED)

    assert code == 0
    assert not world.sent("127.0.0.1", "/api/pull")


def test_a_quote_the_model_made_up_is_unknown_with_no_link(world, captions, machine, run):
    world.ollama.answers["acme/captions"]["checks"][1]["quote"] = (
        "stream(microphone(), cloud=False)"
    )

    code, out, err = run("ask", NEED)

    assert code == 0
    assert out.splitlines()[0] == "Needs checking: acme/captions"
    assert "  unknown  Runs locally: Shown. (quote not found in the source)\n" in out
    assert "live%20demo.py" not in out
    assert f"https://github.com/acme/captions/blob/{captions}/src/stream.py#L4-L5" in out
    assert "Copy it again" not in err  # A note for a session, not for the person.


def test_a_check_on_a_must_have_that_does_not_exist_is_left_out(world, machine, run):
    checks = world.ollama.answers["acme/captions"]["checks"]
    checks[1] |= {"number": 7}
    checks.append(checks[0] | {"status": "unmet", "reason": ""})

    code, out, _ = run("ask", NEED)

    assert code == 0
    assert out.splitlines()[0] == "Needs checking: acme/captions"
    assert "  met      Timestamps while speaking: Shown.\n" in out
    assert "  unknown  Runs locally: Not checked.\n" in out


@pytest.mark.parametrize(
    "host",
    [
        "example.com",
        "192.168.1.20:11434",
        "http://10.0.0.5:11434",
        "https://ollama.com",
        "0.0.0.0",
        "localhost.example.com:11434",
        "ftp://127.0.0.1:11434",
        "127.0.0.1:99999",
    ],
)
def test_an_ollama_host_that_is_not_this_computer_is_refused_before_any_request(
    host, world, machine, run, monkeypatch
):
    monkeypatch.setenv("OLLAMA_HOST", host)

    code, out, err = run("ask", NEED)

    assert (code, out) == (1, "")
    assert "is not an http address on this computer" in err
    assert "unset OLLAMA_HOST" in err
    assert world.requests == []


@pytest.mark.parametrize(
    ("value", "where"),
    [
        ("localhost:11500", ("localhost", 11500)),
        ("http://[::1]:11434", ("::1", 11434)),
        ("127.0.0.1", ("127.0.0.1", 11434)),
    ],
)
def test_an_ollama_host_on_this_computer_is_used(value, where, world, machine, run, monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", value)

    code, _, _ = run("ask", NEED)

    assert code == 0
    ollama = [request for request in world.requests if request.url.host in LOOPBACK]
    assert {(request.url.host, request.url.port) for request in ollama} == {where}


def test_a_model_ollama_runs_in_its_cloud_is_refused_before_any_chat(world, machine, run):
    world.ollama.shown = {"remote_host": "https://ollama.com:443", "remote_model": "test-model"}

    code, out, err = run("ask", NEED)

    assert (code, out) == (1, "")
    assert "Ollama runs test-model:8b on https://ollama.com:443, not on this computer" in err
    assert not world.sent("127.0.0.1", "/api/chat")
    assert all(request.url.host in LOOPBACK for request in world.requests)


def test_an_answer_from_elsewhere_is_refused(world, machine, run):
    world.ollama.answers["plan"] = lambda request: chat(PLAN, remote_model="test-model")

    code, out, err = run("ask", NEED)

    assert (code, out) == (1, "")
    assert "Ollama runs test-model:8b on another computer, not on this computer" in err
    assert all(request.url.host in LOOPBACK for request in world.requests)


def test_requests_go_only_to_github_and_this_computer_and_no_token_to_ollama(
    world, machine, run, monkeypatch
):
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")

    code, _, _ = run("ask", NEED)

    assert code == 0
    hosts = {request.url.host for request in world.requests}
    assert hosts == {"127.0.0.1", "api.github.com", "github.com", "raw.githubusercontent.com"}
    for request in world.sent("127.0.0.1"):
        assert "authorization" not in request.headers
        assert b"test-token" not in request.content
    for request in world.requests:
        if request.url.host not in LOOPBACK:
            assert "timestamps while" not in unquote_plus(str(request.url)).lower()
            assert b"timestamps while" not in request.content.lower()


def test_ollama_is_reached_without_a_proxy_or_a_redirect(world, machine, run, monkeypatch):
    monkeypatch.setenv("ALL_PROXY", "http://proxy.example:8080")
    with local.Ollama(None, print) as model:
        assert (model.http.trust_env, model.http.follow_redirects) == (False, False)
    moved = httpx.Response(302, headers={"location": "http://elsewhere.example/api/tags"})
    world.override = lambda request: (
        moved if request.url.host in LOOPBACK else world.answer(request)
    )

    code, out, err = run("ask", NEED)

    assert (code, out) == (1, "")
    assert "Ollama gave an unexpected answer (HTTP 302) when asked to list its models." in err
    assert {request.url.host for request in world.requests} == {"127.0.0.1"}


def test_a_better_model_is_passed_over_for_memory_and_says_why(world, machine, run, monkeypatch):
    monkeypatch.setattr(local, "MODELS", (BIG, MODEL))
    world.ollama.installed = [BIG.name, MODEL.name]

    code, _, err = run("ask", NEED)

    assert code == 0
    assert (
        "Not using a better model: big-model:32b needs 48 GB of memory; this computer has 32 GB.\n"
        in err
    )
    assert {body["model"] for body in chats(world)} == {MODEL.name}


def test_a_better_model_is_passed_over_when_its_download_leaves_too_little_disk(
    world, machine, run, monkeypatch, isolated
):
    monkeypatch.setattr(local, "MODELS", (BIG, MODEL))
    machine.facts["memory_gb"] = 64.0
    machine.disk["free"] = 30e9

    code, _, err = run("ask", NEED)

    assert code == 0
    assert (
        "Not using a better model: big-model:32b needs 35 GB of free disk (25 GB to download and "
        "10 GB left free); there is 30.0 GB.\n" in err
    )
    assert {body["model"] for body in chats(world)} == {MODEL.name}
    assert not world.sent("127.0.0.1", "/api/pull")
    assert machine.disk["read"] == [isolated]  # ~/.ollama/models does not exist yet.


def test_an_installed_model_needs_no_disk(world, machine, run, monkeypatch):
    monkeypatch.setattr(local, "MODELS", (BIG, MODEL))
    machine.facts["memory_gb"] = 64.0
    machine.disk["free"] = 1e9
    world.ollama.installed = [BIG.name]

    code, _, err = run("ask", NEED)

    assert code == 0
    assert "Not using" not in err
    assert {body["model"] for body in chats(world)} == {BIG.name}


def test_when_no_model_fits_it_says_what_is_missing(world, machine, run, monkeypatch, tmp_path):
    monkeypatch.setattr(local, "MODELS", (BIG, MODEL))
    monkeypatch.setenv("OLLAMA_MODELS", str(tmp_path / "models" / "here"))
    world.ollama.installed = []
    machine.facts["memory_gb"] = 16.0
    machine.disk["free"] = 12e9

    code, out, err = run("ask", NEED)

    assert (code, out) == (1, "")
    assert err == (
        "No local model gitdig ask has tested fits this computer:\n"
        "  big-model:32b needs 48 GB of memory; this computer has 16 GB.\n"
        "  test-model:8b needs 15 GB of free disk (5 GB to download and 10 GB left free); "
        "there is 12.0 GB.\n"
        f"{local.ELSEWHERE}\n"
    )
    assert machine.disk["read"] == [tmp_path]
    assert [request.url.path for request in world.requests] == ["/api/tags"]


def test_without_a_terminal_nothing_is_downloaded(world, machine, run):
    world.ollama.installed = []

    code, out, err = run("ask", NEED)

    assert (code, out) == (1, "")
    assert "test-model:8b is not on this computer yet: a 5 GB download.\n" in err
    assert "Why this model: Stand-in for tests. (tested 2027-01-01).\n" in err
    assert "Free disk where Ollama keeps models: 200.0 GB (" in err
    assert err.endswith("To download it yourself: ollama pull test-model:8b\n")
    assert [request.url.path for request in world.requests] == ["/api/tags"]


def test_in_a_terminal_enter_downloads_it_with_progress(world, machine, run, monkeypatch):
    world.ollama.installed = []
    monkeypatch.setattr(sys, "stdin", Terminal("\n"))

    code, _, err = run("ask", NEED)

    assert code == 0
    assert "Press Enter to download it, or Ctrl-C to cancel.\n" in err
    progress = [line for line in err.splitlines() if line.startswith("Downloading test-model:8b:")]
    assert progress == [f"Downloading test-model:8b: {percent}%" for percent in range(10, 101, 10)]
    [pull] = world.sent("127.0.0.1", "/api/pull")
    assert json.loads(pull.content) == {"model": MODEL.name}


def test_in_a_terminal_ending_input_downloads_nothing(world, machine, run, monkeypatch):
    world.ollama.installed = []
    monkeypatch.setattr(sys, "stdin", Terminal(""))

    code, out, err = run("ask", NEED)

    assert (code, out) == (130, "")
    assert err.endswith("Cancelled.\n")
    assert not world.sent("127.0.0.1", "/api/pull")


def test_a_failed_download_says_what_ollama_said(world, machine, run, monkeypatch):
    world.ollama.installed = []
    world.ollama.pulled = [
        {"status": "pulling manifest"},
        {"error": "pull model manifest: file does not exist"},
    ]
    monkeypatch.setattr(sys, "stdin", Terminal("\n"))

    code, out, err = run("ask", NEED)

    assert (code, out) == (1, "")
    assert err.endswith(
        "Ollama could not download test-model:8b: pull model manifest: file does not exist\n"
    )
    assert not world.sent("127.0.0.1", "/api/chat")


def _timeout(request):
    raise httpx.ReadTimeout("slow", request=request)


FAILURES = {
    "cut off": (
        lambda request: chat('{"language": "Eng', done_reason="length"),
        "test-model:8b's answer was cut off at 3,000 tokens when asked to plan the search",
    ),
    "not JSON": (
        lambda request: chat("Sure! Here is the plan."),
        "test-model:8b did not answer in JSON when asked to plan the search",
    ),
    "a field missing": (
        lambda request: chat({"language": "English", "task": "Captions", "must_haves": ["Live"]}),
        "the answer.queries is missing or of the wrong kind",
    ),
    "a field of another kind": (
        lambda request: chat(PLAN | {"must_haves": "Live"}),
        "the answer.must_haves is missing or of the wrong kind",
    ),
    "load failure": (
        lambda request: httpx.Response(
            500, json={"error": "model requires more system memory (20.0 GiB) than is available"}
        ),
        "Ollama could not run test-model:8b to plan the search: model requires more system "
        "memory (20.0 GiB) than is available",
    ),
    "context filled": (
        lambda request: chat(PLAN, prompt_eval_count=32768 - 3000),
        "filled test-model:8b's 32,768-token context, so Ollama may have cut it",
    ),
    "timeout": (
        _timeout,
        "Ollama did not answer in time when asked to run test-model:8b to plan the search",
    ),
}


@pytest.mark.parametrize(("answer", "message"), FAILURES.values(), ids=FAILURES.keys())
def test_an_answer_that_cannot_be_used_stops_with_a_clear_message(
    answer, message, world, machine, run
):
    world.ollama.answers["plan"] = answer

    code, out, err = run("ask", NEED)

    assert (code, out) == (1, "")
    assert message in err
    assert all(request.url.host in LOOPBACK for request in world.requests)


def test_ollama_not_running_or_not_installed(world, machine, run):
    def refused(request):
        if request.url.host in LOOPBACK:
            raise httpx.ConnectError("Connection refused", request=request)
        return world.answer(request)

    world.override = refused

    code, out, err = run("ask", NEED)

    assert (code, out) == (1, "")
    assert err == (
        "Ollama is not running at http://127.0.0.1:11434, or it is not installed. Install it "
        "from https://ollama.com/download, open it, then ask again.\n"
    )


def test_with_no_model_measured_yet_it_points_to_codex_or_claude_code(
    world, machine, run, monkeypatch
):
    monkeypatch.setattr(local, "MODELS", ())

    code, out, err = run("ask", NEED)

    assert (code, out) == (1, "")
    assert err == (
        "No local model has been good enough for gitdig ask yet. Use gitdig in Codex or Claude "
        "Code instead: gitdig setup, then /gitdig in Claude Code or $gitdig in Codex.\n"
    )
    assert world.requests == []


@pytest.mark.parametrize(
    ("facts", "message"),
    [
        (
            {"chip": "x86_64"},
            "tested only on Macs with Apple silicon; this computer reads as macos on x86_64",
        ),
        (
            {"os": "linux"},
            "tested only on Macs with Apple silicon; this computer reads as linux on arm64",
        ),
        ({"memory_gb": None}, "gitdig could not read this computer's memory"),
    ],
)
def test_only_apple_silicon_with_known_memory_is_tried(facts, message, world, machine, run):
    machine.facts.update(facts)

    code, out, err = run("ask", NEED)

    assert (code, out) == (1, "")
    assert message in err
    assert world.requests == []


def test_each_request_stays_within_the_input_budget_and_says_what_was_cut(world, machine, run):
    guide = "".join(f"Line {number} of a long guide to live captions.\n" for number in range(4000))
    world.repos["acme/captions"]["files"]["README.md"] = "# captions\n" + guide

    code, out, _ = run("ask", NEED)

    assert code == 0
    assert out.startswith("Fits: acme/captions\n")
    bodies = chats(world)
    for body in bodies:
        assert sum(len(message["content"].encode()) for message in body["messages"]) <= 84_000
    cut = r'file="README\.md" cut="shows lines 1-\d+ of 4001; the rest was left out to fit">'
    for body in bodies[2:]:
        assert re.search(cut, body["messages"][1]["content"])
    assert re.search(r' file="src/stream\.py">\n', bodies[3]["messages"][1]["content"])


def _nothing_readable(world):
    world.repos["acme/captions"]["files"] = {"src/model.py": b"\0\0binary"}
    world.ollama.answers["files"] = {
        "repositories": [{"name": "acme/captions", "files": ["src/model.py"]}]
    }


EMPTY = {
    "no search result": (
        lambda world: world.ollama.answers["plan"].update(queries=["zzz nothing"]),
        'No public repository on GitHub matched "zzz nothing". Try other words for the need.',
    ),
    "nothing picked": (
        lambda world: world.ollama.answers["pick"].update(repositories=["someone/else"]),
        "None of the 1 public repositories found looked like a fit. Try other words for the need.",
    ),
    "nothing readable": (
        _nothing_readable,
        "No file could be read from acme/captions, so there is nothing to judge.",
    ),
}


@pytest.mark.parametrize(("change", "message"), EMPTY.values(), ids=EMPTY.keys())
def test_nothing_found_picked_or_readable_is_said_plainly(change, message, world, machine, run):
    change(world)

    code, out, err = run("ask", NEED)

    assert (code, out) == (1, "")
    assert message in err
    assert not any(step(body) not in ("plan", "pick", "files") for body in chats(world))
