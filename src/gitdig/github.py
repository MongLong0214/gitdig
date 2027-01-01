"""Read public GitHub repositories: search, repository record, head, tree and file text."""

import os
import time
from datetime import datetime
from pathlib import PurePosixPath
from urllib.parse import quote

import httpx

API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"

BINARY = set(
    ".png .jpg .jpeg .gif .bmp .ico .webp .tif .tiff .svg .psd .pdf .zip .gz .tgz .bz2 .xz .7z"
    " .rar .tar .jar .war .whl .exe .dll .so .dylib .a .o .obj .lib .bin .dat .wasm .class .pyc"
    " .woff .woff2 .ttf .otf .eot .mp3 .mp4 .m4a .wav .flac .ogg .mov .avi .mkv .webm .onnx .pt"
    " .pth .ckpt .gguf .safetensors .npy .npz .pkl .parquet .sqlite .db .lockb".split()
)
LOCK_FILES = {"package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "go.sum"}
VENDORED = {"node_modules", "vendor", "vendored", "third_party", "third-party", "bower_components"}


class Problem(Exception):
    """Stops the command. The message says what happened and the one thing to do next."""


class GitHubError(Problem):
    pass


class Unreadable(Exception):
    """One file could not be read as text. The others still can."""


class GitHub:
    def __init__(self, http: httpx.Client, token: str | None):
        self.http = http
        self.token = token

    def _api(self, path: str, params: dict | None = None, accept: str = "") -> httpx.Response:
        headers = {
            "Accept": accept or "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        response = self.http.get(f"{API}{path}", params=params, headers=headers)
        self._check(response)
        return response

    def _check(self, response: httpx.Response) -> None:
        headers = response.headers
        limited = headers.get("x-ratelimit-remaining") == "0" or "retry-after" in headers
        if response.status_code in (403, 429) and limited:
            if "retry-after" in headers:
                reset = time.time() + int(headers["retry-after"])
            else:
                reset = int(headers.get("x-ratelimit-reset", time.time()))
            at = datetime.fromtimestamp(reset).strftime("%H:%M")
            if self.token:
                raise GitHubError(
                    f"GitHub rate limit reached (resets at {at}). Try again after that."
                )
            raise GitHubError(
                f"GitHub rate limit reached (resets at {at}). Try again after that. "
                "For a higher limit, the person can choose to start the session with GITHUB_TOKEN set; "
                "a session must not take a token by itself."
            )
        if response.status_code == 401 and self.token:
            raise GitHubError("GitHub rejected GITHUB_TOKEN (or GH_TOKEN). Fix or unset it.")

    def search(self, query: str) -> list[dict]:
        response = self._api("/search/repositories", {"q": f"{query} is:public", "per_page": 10})
        if response.status_code == 422:
            return []
        _ensure_ok(response)
        # Private code must never reach the session, whatever the query or token allows.
        return [item for item in response.json()["items"] if item.get("private") is False]

    def record(self, repo: str) -> dict:
        """The repository record. Refuses a private repository, whatever the token allows."""
        response = self._api(f"/repos/{repo}")
        if response.status_code == 404:
            raise GitHubError(f"GitHub has no public repository {repo}. Check the name.")
        _ensure_ok(response)
        record = response.json()
        if record.get("private") is not False:
            raise GitHubError(
                f"{record.get('full_name') or repo} is private. gitdig reads only public repositories."
            )
        return record

    def head(self, repo: str, branch: str) -> str | None:
        response = self._api(
            f"/repos/{repo}/commits/{quote(branch)}", accept="application/vnd.github.sha"
        )
        if response.status_code in (404, 409, 422):
            return None
        _ensure_ok(response)
        return response.text.strip()

    def release(self, repo: str) -> dict | None:
        """The latest release, or None when the repository has none."""
        response = self._api(f"/repos/{repo}/releases/latest")
        if response.status_code == 404:
            return None
        _ensure_ok(response)
        return response.json()

    def tree(self, repo: str, revision: str) -> tuple[list[str], bool]:
        """Paths of the readable files at this revision, and whether GitHub cut the list."""
        response = self._api(f"/repos/{repo}/git/trees/{quote(revision)}", {"recursive": "1"})
        if response.status_code in (404, 409, 422):
            return [], False
        _ensure_ok(response)
        body = response.json()
        paths = [
            entry["path"]
            for entry in body["tree"]
            if entry["type"] == "blob" and readable(entry["path"])
        ]
        return paths, bool(body.get("truncated"))

    def file(self, repo: str, revision: str, path: str) -> str:
        """The whole file text at this revision (or refs/tags/TAG). Never sends the token."""
        response = self.http.get(f"{RAW}/{repo}/{quote(revision)}/{quote(path)}")
        self._check(response)
        if response.status_code == 404:
            raise Unreadable(f"{path}: not found at {revision}")
        _ensure_ok(response)
        if b"\0" in response.content[:8000]:
            raise Unreadable(f"{path}: binary, not text")
        return response.content.decode("utf-8", errors="replace")


def _ensure_ok(response: httpx.Response) -> None:
    if not response.is_success:
        raise GitHubError(
            f"GitHub answered HTTP {response.status_code} for {response.url.path}. Try again later."
        )


def readable(path: str) -> bool:
    parts = path.split("/")
    name = parts[-1]
    return not (
        PurePosixPath(name).suffix.lower() in BINARY
        or name.endswith((".lock", ".min.js", ".min.css", ".map"))
        or name in LOCK_FILES
        or VENDORED.intersection(parts[:-1])
    )


def path_list(paths: list[str], limit: int) -> str:
    """One path per line. When longer than limit, the deepest directories collapse first into
    "dir/ (N files)", so directories late in the list stay visible. Directories all the paths
    share never collapse. The result can still be longer than limit."""
    entries = dict.fromkeys(paths, 1)
    depth = max((path.count("/") for path in paths), default=0)
    shared = len(os.path.commonprefix([path.split("/")[:-1] for path in paths])) if paths else 0
    while len(_render(entries)) > limit and depth > shared:
        collapsed: dict[str, int] = {}
        for path, count in entries.items():
            parts = path.rstrip("/").split("/")
            key = "/".join(parts[:depth]) + "/" if len(parts) > depth else path
            collapsed[key] = collapsed.get(key, 0) + count
        entries = collapsed
        depth -= 1
    return _render(entries)


def _render(entries: dict[str, int]) -> str:
    return "\n".join(
        f"{path} ({count} file{'' if count == 1 else 's'})" if path.endswith("/") else path
        for path, count in entries.items()
    )
