"""A fake GitHub and OpenAI behind one httpx mock transport, and the CLI run against them."""

import hashlib
import io
import json
import socket
import threading
import time
import urllib.request
import webbrowser
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlencode, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from gitdig.chatgpt import ISSUER, SCOPES
from gitdig.cli import main

STREAM_PY = """import sys

def stream(audio):
    for segment in transcribe(audio, timestamps=True):
        print(segment.start, segment.text)
"""
DEMO_PY = "stream(microphone(), local=True)\n"
README = "# captions\nLive captions with timestamps.\nStart with: captions --live\n"


def sse(events: list[dict]) -> bytes:
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def completed(answer: dict) -> list[dict]:
    text = json.dumps(answer)
    return [
        {"type": "response.created", "response": {"id": "resp_1"}},
        {"type": "response.output_text.delta", "delta": text[:20]},
        {"type": "response.output_text.delta", "delta": text[20:]},
        {"type": "response.completed", "response": {"id": "resp_1", "status": "completed"}},
    ]


def check(
    number: int, status: str, path: str = "", quote: str = "", reason: str = "Shown."
) -> dict:
    return {"number": number, "status": status, "reason": reason, "path": path, "quote": quote}


def verdict(
    *checks: dict, gets: str = "Live captions in the terminal.", successor: str = ""
) -> dict:
    return {
        "kind": "app",
        "gets": gets,
        "catch": "Needs a microphone.",
        "start": "Run captions --live",
        "successor": successor,
        "checks": list(checks),
    }


class TTY(io.StringIO):
    def isatty(self) -> bool:
        return True


class World:
    def __init__(self, key):
        self.key = key
        self.requests: list[httpx.Request] = []
        self.repos: dict[str, dict] = {}
        self.answers: dict = {}
        self.verdicts: dict[str, dict] = {}
        self.models = [{"slug": "gpt-test", "display_name": "GPT Test", "visibility": "list"}]
        self.granted = SCOPES
        self.id_nonce = None
        self.authorize: dict = {}
        self.refresh = (200, {})
        self.revoke_status = 200
        self.revoked: set[str] = set()

    def add_repo(self, name: str, files: dict[str, str], **item) -> str:
        sha = hashlib.sha1(name.encode()).hexdigest()
        item = {
            "full_name": name,
            "description": "",
            "default_branch": "main",
            "private": False,
            "stargazers_count": 1,
        } | item
        self.repos[name] = {"item": item, "sha": sha, "files": files}
        return sha

    def sent(self, host: str, path: str = "") -> list[httpx.Request]:
        return [r for r in self.requests if r.url.host == host and r.url.path.startswith(path)]

    def model_requests(self) -> list[dict]:
        return [json.loads(r.content) for r in self.sent("api.openai.com", "/v1/responses")]

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host, path = request.url.host, request.url.path
        if host == "api.github.com":
            return self._github(path)
        if host == "raw.githubusercontent.com":
            owner, name, sha, file = path.lstrip("/").split("/", 3)
            repo = self.repos.get(f"{owner}/{name}")
            if repo and repo["sha"] == sha and file in repo["files"]:
                return httpx.Response(200, text=repo["files"][file])
            return httpx.Response(404)
        if host == "api.openai.com" and request.headers["authorization"] in self.revoked:
            return httpx.Response(
                401, json={"error": {"code": "subscription_sharing_invalid_user"}}
            )
        if host == "api.openai.com" and path == "/v1/models":
            return httpx.Response(200, json={"models": self.models})
        if host == "api.openai.com" and path == "/v1/responses":
            return self._respond(json.loads(request.content))
        if host == "auth.openai.com":
            return self._auth(path, dict(parse_qsl(request.content.decode())))
        return httpx.Response(404)

    def _github(self, path: str) -> httpx.Response:
        if path == "/search/repositories":
            return httpx.Response(200, json={"items": [r["item"] for r in self.repos.values()]})
        parts = path.split("/")
        repo = self.repos.get(f"{parts[2]}/{parts[3]}")
        if repo is None:
            return httpx.Response(404)
        if parts[4] == "commits":
            return httpx.Response(200, text=repo["sha"])
        tree = [{"path": p, "type": "blob"} for p in repo["files"]]
        return httpx.Response(200, json={"sha": repo["sha"], "tree": tree, "truncated": False})

    def _respond(self, body: dict) -> httpx.Response:
        name = body["text"]["format"]["name"]
        if name == "verdict":
            text = body["input"][0]["content"]
            answer = next(v for repo, v in self.verdicts.items() if f"Repository: {repo} " in text)
        else:
            answer = self.answers[name]
        events = answer if isinstance(answer, list) else completed(answer)
        return httpx.Response(
            200, content=sse(events), headers={"content-type": "text/event-stream"}
        )

    def _auth(self, path: str, form: dict) -> httpx.Response:
        if path == "/.well-known/jwks.json":
            jwk = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
            return httpx.Response(200, json={"keys": [jwk | {"kid": "test-key", "alg": "RS256"}]})
        if path == "/api/accounts/oauth/revoke":
            return httpx.Response(self.revoke_status)
        if form.get("grant_type") == "refresh_token":
            status, body = self.refresh
            return httpx.Response(status, json=body)
        now = int(time.time())
        claims = {
            "iss": ISSUER,
            "aud": form["client_id"],
            "sub": "user-1",
            "email": "person@example.com",
            "iat": now,
            "exp": now + 3600,
            "nonce": self.id_nonce or self.authorize["nonce"],
        }
        id_token = jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": "test-key"})
        return httpx.Response(
            200,
            json={
                "access_token": "access-1",
                "refresh_token": "refresh-1",
                "id_token": id_token,
                "token_type": "Bearer",
                "expires_in": 3600,
                "scope": self.granted,
            },
        )

    def browser(self, **reply):
        """Stands in for the system browser: hits the real loopback listener like OpenAI would."""

        def open_(url: str) -> bool:
            self.authorize = dict(parse_qsl(urlsplit(url).query))
            redirect = self.authorize["redirect_uri"]
            query = {
                "code": "code-1",
                "state": self.authorize["state"],
                "client_id": "oaiapp_issued",
                "scope": self.granted,
            } | reply
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

            def visit():
                # Chrome keeps spare connections open that never send a request.
                self.spare = socket.create_connection(("127.0.0.1", urlsplit(redirect).port))
                for target in (
                    redirect.replace("/auth/callback", "/favicon.ico"),
                    f"{redirect}?{urlencode(query)}",
                ):
                    try:
                        opener.open(target, timeout=10).read()
                    except OSError:
                        pass

            threading.Thread(target=visit, daemon=True).start()
            return True

        return open_


@pytest.fixture(scope="session")
def key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    for name in ("GITHUB_TOKEN", "GH_TOKEN", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(webbrowser, "open", lambda url: pytest.fail("a real browser was opened"))
    return tmp_path / "config" / "gitdig"


@pytest.fixture
def world(key):
    return World(key)


@pytest.fixture
def scenario(world):
    """One repository that meets both must-haves, with quotes that are really in its files."""
    world.add_repo(
        "acme/captions",
        {
            "README.md": README,
            "src/stream.py": STREAM_PY,
            "examples/live demo.py": DEMO_PY,
            "assets/logo.png": "png",
            "package-lock.json": "{}",
        },
        description="Live captions",
    )
    world.answers = {
        "plan": {
            "language": "English",
            "task": "Live captions with timestamps",
            "must_haves": ["Timestamps while speaking", "Runs locally"],
            "queries": ["live captions timestamps"],
        },
        "pick": {"repositories": ["acme/captions"]},
        "files": {
            "repositories": [
                {
                    "name": "acme/captions",
                    "files": ["src/stream.py", "examples/live demo.py", "not/in/tree.py"],
                }
            ]
        },
    }
    world.verdicts["acme/captions"] = verdict(
        check(
            1,
            "met",
            "src/stream.py",
            "for segment in transcribe(audio, timestamps=True):\n  print(segment.start, segment.text)",
        ),
        check(2, "met", "examples/live demo.py", "stream(microphone(), local=True)"),
    )
    return world


@pytest.fixture
def record(isolated):
    """A signed-in account; returns a function that reads the saved record back."""
    isolated.mkdir(parents=True)
    saved = {
        "email": "person@example.com",
        "issuer": ISSUER,
        "subject": "user-1",
        "client_id": "oaiapp_issued",
        "ext_agent_host_id": "urn:uuid:00000000-0000-4000-8000-000000000000",
        "id_token": "old-id-token",
        "access_token": "access-1",
        "refresh_token": "refresh-1",
        "token_type": "Bearer",
        "expires_in": 3600,
        "scopes": SCOPES.split(),
        "saved_at": datetime.now(UTC).isoformat(),
        "welcomed": True,
    }
    (isolated / "chatgpt.json").write_text(json.dumps(saved))
    return lambda: json.loads((isolated / "chatgpt.json").read_text())


@pytest.fixture
def run(world, capsys):
    def run(*argv: str) -> tuple[int, str, str]:
        code = main(list(argv), transport=httpx.MockTransport(world.handle))
        out, err = capsys.readouterr()
        return code, out, err

    return run
