"""A fake GitHub and a fake Ollama behind the httpx mock transport, and the CLI run against them."""

import hashlib
import io
import json
import re
import shlex
import sys
import tempfile

import httpx
import pytest

from gitdig import install
from gitdig.cli import main

STREAM_PY = """import sys

def stream(audio):
    for segment in transcribe(audio, timestamps=True):
        print(segment.start, segment.text)
"""
DEMO_PY = "stream(microphone(), local=True)\n"
README = "# captions\nLive captions with timestamps.\nStart with: captions --live\n"
BLOCK = re.compile(
    r'<(data-[0-9a-f]{8}) (\w+)="([^"]*)" lines="(\d+)-(\d+) of (\d+)">\n(.*?)\n</\1>', re.S
)
LOOPBACK = ("127.0.0.1", "localhost", "::1")


def chat(answer: object, **fields) -> httpx.Response:
    """Ollama's /api/chat reply carrying the answer, JSON unless it is text already."""
    content = answer if isinstance(answer, str) else json.dumps(answer)
    body = {
        "model": "test",
        "message": {"role": "assistant", "content": content},
        "done": True,
        "done_reason": "stop",
        "prompt_eval_count": 1200,
        "eval_count": 300,
    }
    return httpx.Response(200, json=body | fields)


def step(body: dict) -> str:
    """Which step a chat request is: plan, pick, files, or the repository it judges."""
    properties = body["format"]["properties"]
    if "queries" in properties:
        return "plan"
    if "checks" in properties:
        return re.search(r"^Repository: (\S+)$", body["messages"][1]["content"], re.M)[1]
    return "files" if properties["repositories"]["items"]["type"] == "object" else "pick"


class Ollama:
    """A fake Ollama on this computer: its installed models, what /api/show adds, the events of a
    download, and each step's answer, a dict for the JSON content or a function of the request."""

    def __init__(self):
        self.installed: list[str] = []
        self.shown: dict = {}
        progress = [
            {"status": "pulling 3f2a", "digest": "sha256:3f2a", "total": 1000, "completed": done}
            for done in range(0, 1001, 25)
        ]
        self.pulled = [{"status": "pulling manifest"}, *progress, {"status": "success"}]
        self.answers: dict[str, object] = {}

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/tags":
            models = [{"name": name, "model": name} for name in self.installed]
            return httpx.Response(200, json={"models": models})
        body = json.loads(request.content)
        if path == "/api/show":
            # Like Ollama, a name without a tag is the :latest one.
            if not {body["model"], f"{body['model']}:latest"} & set(self.installed):
                return httpx.Response(404, json={"error": f"model '{body['model']}' not found"})
            return httpx.Response(200, json={"modelfile": "", "details": {}} | self.shown)
        if path == "/api/pull":
            self.installed.append(body["model"])
            lines = "".join(json.dumps(event) + "\n" for event in self.pulled)
            return httpx.Response(200, content=lines.encode())
        if path == "/api/chat":
            answer = self.answers[step(body)]
            return answer(request) if callable(answer) else chat(answer)
        return httpx.Response(404)


class World:
    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.repos: dict[str, dict] = {}
        self.renamed: dict[str, str] = {}
        self.override = None
        self.ollama = Ollama()

    def add_repo(
        self, name: str, files: dict[str, str | bytes], release: dict | None = None, **item
    ) -> str:
        """release: {"tag": ..., "date": "YYYY-MM-DD", "files": {...}}, the files at that tag,
        and optionally "assets": [...], the names of the files attached to the release."""
        sha = hashlib.sha1(name.encode()).hexdigest()
        item = {
            "full_name": name,
            "description": "",
            "default_branch": "main",
            "private": False,
            "stargazers_count": 1,
            "language": "Python",
            "topics": [],
            "license": None,
            "pushed_at": "2026-11-02T10:00:00Z",
            "created_at": "2025-03-10T10:00:00Z",
            "archived": False,
            "fork": False,
        } | item
        self.repos[name.lower()] = {"item": item, "sha": sha, "files": files, "release": release}
        return sha

    def sent(self, host: str, path: str = "") -> list[httpx.Request]:
        return [r for r in self.requests if r.url.host == host and r.url.path.startswith(path)]

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.override:
            return self.override(request)
        return self.answer(request)

    def answer(self, request: httpx.Request) -> httpx.Response:
        signed = "authorization" in request.headers
        host, path = request.url.host, request.url.path
        if host in LOOPBACK:
            return self.ollama.handle(request)
        if host == "github.com" and path.endswith("/releases/latest"):
            return self._latest(path.removesuffix("/releases/latest").lstrip("/"), signed)
        if host == "github.com":
            return self._upload_pack(request, signed)
        if host == "raw.githubusercontent.com":
            owner, name, ref_and_file = path.lstrip("/").split("/", 2)
            repo = self._repo(f"{owner}/{name}", signed)
            content = self._raw(repo, ref_and_file) if repo else None
            if content is None:
                return httpx.Response(404)
            return httpx.Response(200, content=_bytes(content))
        if host != "api.github.com":
            return httpx.Response(404)
        if path == "/search/repositories":
            words = request.url.params["q"].lower().split()
            found = [r["item"] for r in self.repos.values() if _matches(r["item"], words)]
            return httpx.Response(200, json={"items": found})
        parts = path.split("/")
        name = f"{parts[2]}/{parts[3]}"
        if name in self.renamed:
            moved = path.replace(name, self.renamed[name], 1)
            return httpx.Response(301, headers={"location": f"https://api.github.com{moved}"})
        repo = self._repo(name, signed)
        if repo is None:
            return httpx.Response(404)
        if len(parts) == 4:
            return httpx.Response(200, json=repo["item"])
        if parts[4] == "commits":
            if repo["sha"] is None:
                return httpx.Response(409, json={"message": "Git Repository is empty."})
            return httpx.Response(200, text=repo["sha"])
        if parts[4] == "releases":
            release = repo["release"]
            if not release:
                return httpx.Response(404, json={"message": "Not Found"})
            published = f"{release['date']}T12:00:00Z"
            assets = [{"name": name} for name in release.get("assets", [])]
            body = {"tag_name": release["tag"], "published_at": published, "assets": assets}
            return httpx.Response(200, json=body)
        if parts[6] != repo["sha"]:
            return httpx.Response(404)
        tree = [{"path": p, "type": "blob"} for p in repo["files"]]
        return httpx.Response(200, json={"sha": repo["sha"], "tree": tree, "truncated": False})

    def _upload_pack(self, request: httpx.Request, signed: bool) -> httpx.Response:
        """git's protocol v2 ls-refs for HEAD, like github.com: one pkt-line and a flush, or only
        the flush for an empty repository."""
        match = re.fullmatch(r"/([^/]+/[^/]+)\.git/git-upload-pack", request.url.path)
        if not match or request.method != "POST" or b"command=ls-refs" not in request.content:
            return httpx.Response(404)
        if request.headers.get("git-protocol") != "version=2":
            return httpx.Response(400)
        repo = self._repo(match[1], signed)
        if repo is None:
            return httpx.Response(401, text="Repository not found.")
        if repo["sha"] is None:
            return httpx.Response(200, content=b"0000")
        line = f"{repo['sha']} HEAD symref-target:refs/heads/{repo['item']['default_branch']}\n"
        return httpx.Response(200, content=f"{len(line) + 4:04x}{line}0000".encode())

    def _latest(self, name: str, signed: bool) -> httpx.Response:
        """Like github.com: a redirect to the latest release's tag page, or to the releases page
        when there is none."""
        repo = self._repo(name, signed)
        if repo is None:
            return httpx.Response(404)
        release = repo["release"]
        where = f"releases/tag/{release['tag']}" if release else "releases"
        location = f"https://github.com/{repo['item']['full_name']}/{where}"
        return httpx.Response(302, headers={"location": location})

    def _raw(self, repo: dict, ref_and_file: str) -> str | bytes | None:
        """A file by revision, by refs/tags/TAG, or by a tag name without a slash, like GitHub."""
        refs = [(repo["sha"], repo["files"])]
        if release := repo["release"]:
            refs.append((f"refs/tags/{release['tag']}", release["files"]))
            if "/" not in release["tag"]:
                refs.append((release["tag"], release["files"]))
        for ref, files in refs:
            file = ref_and_file.removeprefix(f"{ref}/")
            if file != ref_and_file and file in files:
                return files[file]
        return None

    def _repo(self, name: str, signed: bool) -> dict | None:
        repo = self.repos.get(name.lower())
        # A private repository is visible only with a token that allows it.
        if repo and repo["item"]["private"] and not signed:
            return None
        return repo


def _bytes(content: str | bytes) -> bytes:
    return content if isinstance(content, bytes) else content.encode()


def _matches(item: dict, words: list[str]) -> bool:
    # Like GitHub: every word must be in the name, description or topics.
    text = " ".join([item["full_name"], item["description"] or "", *item["topics"]]).lower()
    return all(word == "is:public" or word in text for word in words)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    home, bin_, temp = tmp_path / "home", tmp_path / "bin", tmp_path / "tmp"
    for folder in (home, bin_, temp):
        folder.mkdir()
    monkeypatch.setenv("HOME", str(home))
    # The system temporary directory, where answers fetched without a token are kept.
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    monkeypatch.setenv("PATH", str(bin_))
    for name in ("GITHUB_TOKEN", "GH_TOKEN", "CLAUDE_CONFIG_DIR", "CODEX_HOME"):
        monkeypatch.delenv(name, raising=False)
    return home


@pytest.fixture
def world():
    return World()


@pytest.fixture
def captions(world):
    """One public repository; returns its revision."""
    return world.add_repo(
        "acme/captions",
        {
            "README.md": README,
            "src/stream.py": STREAM_PY,
            "examples/live demo.py": DEMO_PY,
            "assets/logo.png": b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR",
            "package-lock.json": "{}",
        },
        description="Live captions",
        topics=["captions", "speech"],
        license={"spdx_id": "MIT"},
    )


@pytest.fixture
def run(world, capsys, monkeypatch):
    def run(*argv: str, stdin: object = None) -> tuple[int, str, str]:
        if stdin is not None:
            text = stdin if isinstance(stdin, str) else json.dumps(stdin)
            monkeypatch.setattr(sys, "stdin", io.StringIO(text))
        code = main(list(argv), transport=httpx.MockTransport(world.handle))
        out, err = capsys.readouterr()
        return code, out, err

    return run


@pytest.fixture
def pages(run):
    """Runs a read and then every next command it prints. Returns each call's output and every
    block printed, as (path, first, last, total, text)."""

    def pages(*argv: str) -> tuple[list[str], list[tuple]]:
        outputs, blocks = [], []
        while argv:
            code, out, _ = run(*argv)
            assert code == 0
            outputs.append(out)
            blocks += [(m[3], int(m[4]), int(m[5]), int(m[6]), m[7]) for m in BLOCK.finditer(out)]
            nexts = [line for line in out.splitlines() if line.startswith("Next: ")]
            argv = tuple(shlex.split(nexts[0].removeprefix("Next: "))[1:]) if nexts else ()
            assert len(outputs) < 50
        return outputs, blocks

    return pages


@pytest.fixture
def skill(tmp_path, monkeypatch):
    """The packaged skill, or a stand-in outside the repository while it is not written yet."""
    if install.SKILL.is_file():
        return install.SKILL.read_text(encoding="utf-8")
    stand_in = tmp_path / "stand-in" / "SKILL.md"
    stand_in.parent.mkdir()
    stand_in.write_text("---\nname: gitdig\ndescription: stand-in\n---\nStand-in skill.\n")
    monkeypatch.setattr(install, "SKILL", stand_in)
    return stand_in.read_text()
