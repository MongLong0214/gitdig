"""Fewer GitHub API requests without a token (60 an hour allowed), with nothing checked less."""

import json
import os
import re
import time

import httpx
import pytest
from conftest import README

HOUR = 60 * 60
LIMITED = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1767225600"}
OTHER = "c" * 40


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "tmp" / f"gitdig-{os.getuid()}"


def spent(world) -> tuple[list[str], int]:
    """The API paths and the git protocol requests since the last call."""
    api = [request.url.path for request in world.sent("api.github.com")]
    git = len(world.sent("github.com"))
    world.requests.clear()
    return api, git


def first_read(sha: str) -> list[str]:
    return [
        "/repos/acme/captions",
        f"/repos/acme/captions/git/trees/{sha}",
        "/repos/acme/captions/releases/latest",
    ]


def same(out: str) -> str:
    return re.sub(r"data-[0-9a-f]{8}", "data-tag", out)


def kept(folder) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in folder.iterdir()} if folder.exists() else {}


def test_without_a_token_reading_again_or_listing_that_commit_asks_no_api(world, captions, run):
    code, first, _ = run("read", "acme/captions")
    assert code == 0
    assert spent(world) == (first_read(captions), 1)

    code, again, err = run("read", "acme/captions")
    assert (code, err) == (0, "")
    assert same(again) == same(first)
    assert spent(world) == ([], 1)

    code, out, err = run("read", f"acme/captions@{captions}", "src/")
    assert (code, err) == (0, "")
    assert re.search(r'directory="src/" files="1">\nsrc/stream\.py\n</', out)
    assert spent(world) == ([], 0)


def test_with_a_token_nothing_is_kept_or_reused(world, captions, run, monkeypatch, folder):
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    assert run("read", "acme/captions")[0] == 0
    assert spent(world) == (first_read(captions), 1)
    assert not folder.exists()

    monkeypatch.delenv("GITHUB_TOKEN")
    assert run("read", "acme/captions")[0] == 0
    assert spent(world) == (first_read(captions), 1)
    entries = kept(folder)
    assert entries

    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    assert run("read", "acme/captions")[0] == 0
    assert spent(world) == (first_read(captions), 1)
    assert run("read", f"acme/captions@{captions}", "src/")[0] == 0
    assert spent(world) == (first_read(captions)[:2], 0)
    assert kept(folder) == entries


def test_a_private_repository_is_refused_with_a_token_after_a_tokenless_run_kept_it(
    world, run, monkeypatch, folder
):
    sha = world.add_repo("acme/secret", {"README.md": "internal plans", "src/plan.py": "x\n"})
    assert run("read", "acme/secret")[0] == 0
    assert run("read", f"acme/secret@{sha}", "src/")[0] == 0
    assert kept(folder)
    world.repos["acme/secret"]["item"]["private"] = True
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    spent(world)

    for argv in (["acme/secret"], [f"acme/secret@{sha}", "src/"]):
        code, out, err = run("read", *argv)
        assert (code, out) == (1, "")
        assert "acme/secret is private. gitdig reads only public repositories." in err
    assert spent(world) == (["/repos/acme/secret", "/repos/acme/secret"], 0)


def test_a_listing_without_a_token_still_names_a_repository_it_cannot_see(world, run):
    sha = world.add_repo("acme/secret", {"src/plan.py": "x\n"}, private=True)

    for name in ("acme/nope", "acme/secret"):
        code, out, err = run("read", f"{name}@{sha}", "src/")
        assert (code, out) == (1, "")
        assert f"GitHub has no public repository {name}. Check the name." in err
        assert spent(world) == ([f"/repos/{name}/git/trees/{sha}", f"/repos/{name}"], 0)


def test_the_token_is_never_sent_to_github_com(world, captions, run, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")

    assert run("read", "acme/captions")[0] == 0

    [git] = world.sent("github.com")
    assert "authorization" not in git.headers
    assert b"test-token" not in git.content
    api = world.sent("api.github.com")
    assert {request.headers["authorization"] for request in api} == {"Bearer test-token"}


def test_a_new_commit_within_the_hour_is_seen_and_its_tree_fetched(world, captions, run):
    assert run("read", "acme/captions")[0] == 0
    spent(world)
    repo = world.repos["acme/captions"]
    repo["sha"], repo["files"] = OTHER, repo["files"] | {"src/new.py": "pass\n"}

    code, out, _ = run("read", "acme/captions")

    assert code == 0
    assert f"revision: {OTHER} (default branch main)" in out
    assert "src/new.py" in out
    assert spent(world) == ([f"/repos/acme/captions/git/trees/{OTHER}"], 1)


def _pkt(line: str) -> bytes:
    return f"{len(line) + 4:04x}{line}".encode()


def _timeout(request):
    raise httpx.ReadTimeout("slow", request=request)


HEAD = f"{OTHER} HEAD symref-target:refs/heads/main\n"
GIT_ANSWERS = {
    "error": lambda request: httpx.Response(500),
    "timeout": _timeout,
    "not found": lambda request: httpx.Response(401, text="Repository not found."),
    "other branch": lambda request: httpx.Response(
        200, content=_pkt(HEAD.replace("main", "develop")) + b"0000"
    ),
    "uppercase": lambda request: httpx.Response(
        200, content=_pkt(HEAD.replace(OTHER, OTHER.upper())) + b"0000"
    ),
    "wrong length": lambda request: httpx.Response(200, content=b"0099" + HEAD.encode() + b"0000"),
    "two lines": lambda request: httpx.Response(200, content=_pkt(HEAD) * 2 + b"0000"),
    "no flush": lambda request: httpx.Response(200, content=_pkt(HEAD)),
}


@pytest.mark.parametrize("git", GIT_ANSWERS.values(), ids=GIT_ANSWERS.keys())
def test_the_head_falls_back_to_the_api_for_any_other_answer(git, world, captions, run):
    world.override = lambda request: (
        git(request) if request.url.host == "github.com" else world.answer(request)
    )

    code, out, err = run("read", "acme/captions")

    assert (code, err) == (0, "")
    assert f"revision: {captions} (default branch main)" in out
    assert "/repos/acme/captions/commits/main" in spent(world)[0]


def test_an_empty_repository_still_says_there_is_nothing_to_read(world, run):
    world.add_repo("acme/empty", {})
    world.repos["acme/empty"]["sha"] = None

    code, out, err = run("read", "acme/empty")

    assert (code, out) == (1, "")
    assert "acme/empty has no commits on main, so there is nothing to read." in err
    assert spent(world) == (["/repos/acme/empty", "/repos/acme/empty/commits/main"], 1)


def test_an_hour_later_the_record_and_release_are_asked_again_not_the_tree(
    world, captions, run, folder
):
    assert run("read", "acme/captions")[0] == 0
    spent(world)
    for path in folder.iterdir():
        entry = json.loads(path.read_text())
        path.write_text(json.dumps(entry | {"saved": entry["saved"] - HOUR - 1}))

    assert run("read", "acme/captions")[0] == 0

    assert spent(world) == (["/repos/acme/captions", "/repos/acme/captions/releases/latest"], 1)


def test_entries_older_than_a_day_are_deleted_when_writing(world, captions, run, folder):
    assert run("read", "acme/captions")[0] == 0
    (folder / "left-behind.tmp").write_text("x")
    old = time.time() - 24 * HOUR - 60
    for path in folder.iterdir():
        os.utime(path, (old, old))
    world.add_repo("acme/other", {"README.md": README})

    assert run("read", "acme/other")[0] == 0

    keys = sorted(json.loads(path.read_text())["key"] for path in folder.iterdir())
    assert [key.split()[:2] for key in keys] == [
        ["record", "acme/other"],
        ["release", "acme/other"],
        ["tree", "acme/other"],
    ]


def _entry(change):
    def damage(text: str) -> str:
        entry = json.loads(text)
        change(entry)
        return json.dumps(entry)

    return damage


DAMAGE = {
    "cut short": lambda text: text[: len(text) // 2],
    "not an object": lambda text: "[]",
    "another key": _entry(lambda entry: entry.update(key="record acme/other")),
    "saved later than now": _entry(lambda entry: entry.update(saved=time.time() + HOUR)),
    "answer in a list": _entry(lambda entry: entry.update(value=[entry["value"]])),
    "every field of another type": _entry(
        lambda entry: entry.update(value={k: [v] for k, v in entry["value"].items()})
    ),
}


@pytest.mark.parametrize("damage", DAMAGE.values(), ids=DAMAGE.keys())
def test_a_damaged_entry_is_ignored(damage, world, run, folder):
    release = {"tag": "v1.8.2", "date": "2026-10-01", "files": {}, "assets": ["app.dmg"]}
    sha = world.add_repo("acme/captions", {"README.md": README}, release=release)
    code, first, _ = run("read", "acme/captions")
    assert code == 0
    spent(world)
    for path in folder.iterdir():
        path.write_text(damage(path.read_text()))

    code, again, err = run("read", "acme/captions")

    assert (code, err) == (0, "")
    assert same(again) == same(first)
    assert spent(world) == (first_read(sha), 1)


def _symlink(folder, monkeypatch):
    elsewhere = folder.with_name("elsewhere")
    folder.rename(elsewhere)
    folder.symlink_to(elsewhere)
    return elsewhere


def _open_to_others(folder, monkeypatch):
    folder.chmod(0o755)
    return folder


def _someone_elses(folder, monkeypatch):
    uid = os.getuid() + 1
    theirs = folder.with_name(f"gitdig-{uid}")
    folder.rename(theirs)
    monkeypatch.setattr(os, "getuid", lambda: uid)
    return theirs


UNTRUSTED = {
    "symlink": _symlink,
    "open to others": _open_to_others,
    "someone else's": _someone_elses,
}


@pytest.mark.parametrize("untrust", UNTRUSTED.values(), ids=UNTRUSTED.keys())
def test_an_untrusted_cache_folder_is_neither_read_nor_written(
    untrust, world, captions, run, folder, monkeypatch
):
    assert run("read", "acme/captions")[0] == 0
    spent(world)
    where = untrust(folder, monkeypatch)
    entries = kept(where)

    for _ in range(2):
        code, _, err = run("read", "acme/captions")
        assert (code, err) == (0, "")
        assert spent(world) == (first_read(captions), 1)
    assert kept(where) == entries


@pytest.mark.parametrize("unwritable", ["temporary directory", "cache folder"])
def test_an_unwritable_cache_means_no_cache_and_no_error(
    unwritable, world, captions, run, folder, tmp_path
):
    target = folder if unwritable == "cache folder" else tmp_path / "tmp"
    target.mkdir(exist_ok=True)
    target.chmod(0o500)
    try:
        for _ in range(2):
            code, out, err = run("read", "acme/captions")
            assert (code, err) == (0, "")
            assert f"revision: {captions} " in out
            assert spent(world) == (first_read(captions), 1)
        assert run("read", f"acme/captions@{captions}", "src/")[0] == 0
        assert spent(world) == (first_read(captions)[1:2], 0)
    finally:
        target.chmod(0o700)
    assert kept(folder) == {}


@pytest.mark.parametrize(
    ("kind", "answer"),
    [
        ("record", lambda: httpx.Response(403, headers=LIMITED)),
        ("tree", lambda: httpx.Response(403, headers=LIMITED)),
        ("release", lambda: httpx.Response(403, headers=LIMITED)),
        ("release", lambda: httpx.Response(502)),
    ],
)
def test_a_rate_limit_or_error_answer_is_not_kept(kind, answer, world, captions, run, folder):
    index = ["record", "tree", "release"].index(kind)
    failing = first_read(captions)[index]
    world.override = lambda request: (
        answer() if request.url.path == failing else world.answer(request)
    )

    code, out, err = run("read", "acme/captions")

    assert (code, out) == (1, "")
    assert "GitHub rate limit reached" in err or "GitHub answered HTTP 502" in err
    assert (
        sorted(json.loads(p.read_text())["key"].split()[0] for p in folder.iterdir())
        == [
            "record",
            "tree",
        ][:index]
    )
    world.override = None
    spent(world)
    assert run("read", "acme/captions")[0] == 0
    assert spent(world) == (first_read(captions)[index:], 1)
