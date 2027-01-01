"""Read public GitHub repositories: search, repository record, head, tree and file text."""

import os
import re
import time
from datetime import datetime
from pathlib import PurePosixPath
from urllib.parse import quote, unquote, urlsplit

import httpx

from gitdig import cache

API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"
GIT = "https://github.com"
HOUR = 60 * 60
COMMIT = re.compile(r"[0-9a-f]{40}")
# git's protocol v2 asked for where HEAD points: one pkt-line, then a flush.
ADVERTISED = re.compile(rb"([0-9a-f]{4})([0-9a-f]{40}) HEAD symref-target:(\S+)\n?0000")
# The fields a cache keeps and their types. An entry that does not fit is ignored.
RECORD = {
    "full_name": str,
    "default_branch": str,
    "private": bool,
    "description": str | None,
    "license": {"spdx_id": str | None},
    "pushed_at": str | None,
    "archived": bool,
    "parent": {"full_name": str | None},
}
RELEASE = {"tag_name": str, "published_at": str | None, "assets": [{"name": str}]}
TREE = {"paths": [str], "truncated": bool}
# pkt-lines: ls-refs, agent, delimiter, symrefs, ref-prefix HEAD, flush.
LS_REFS = b"0014command=ls-refs\n0011agent=gitdig\n0001000csymrefs\n0014ref-prefix HEAD\n0000"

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

    def _cached(self, key: str, max_age: float) -> object:
        # A token can see private repositories: with one, nothing is kept or reused.
        return None if self.token else cache.get(key, max_age)

    def _keep(self, key: str, value: object) -> None:
        if not self.token:
            cache.put(key, value)

    def record(self, repo: str) -> dict:
        """The repository record. Refuses a private repository, whatever the token allows."""
        key = f"record {repo.lower()}"
        record = self._cached(key, HOUR)
        if not _fits(record, RECORD):
            response = self._api(f"/repos/{repo}")
            if response.status_code == 404:
                raise GitHubError(f"GitHub has no public repository {repo}. Check the name.")
            _ensure_ok(response)
            record = response.json()
            if record.get("private") is False:
                self._keep(key, _pick(record, RECORD))
        if record.get("private") is not False:
            raise GitHubError(
                f"{record.get('full_name') or repo} is private. gitdig reads only public repositories."
            )
        return record

    def head(self, repo: str, branch: str) -> str | None:
        """The newest commit on the branch, always asked afresh."""
        if sha := self._advertised(repo, branch):
            return sha
        response = self._api(
            f"/repos/{repo}/commits/{quote(branch)}", accept="application/vnd.github.sha"
        )
        if response.status_code in (404, 409, 422):
            return None
        _ensure_ok(response)
        return response.text.strip()

    def _advertised(self, repo: str, branch: str) -> str | None:
        """The commit HEAD points to, from git's own protocol on github.com, which does not count
        against the API limit. Never sends the token. None for anything but the expected answer."""
        headers = {
            "Git-Protocol": "version=2",
            "Content-Type": "application/x-git-upload-pack-request",
        }
        try:
            response = self.http.post(
                f"{GIT}/{repo}.git/git-upload-pack", content=LS_REFS, headers=headers, timeout=10
            )
        except httpx.HTTPError:
            return None
        match = ADVERTISED.fullmatch(response.content) if response.status_code == 200 else None
        if (
            match
            and int(match[1], 16) == len(match[0]) - 4
            and (branch == "HEAD" or match[3] == f"refs/heads/{branch}".encode())
        ):
            return match[2].decode()
        return None

    def release(self, repo: str) -> dict | None:
        """The latest release, or None when the repository has none."""
        key = f"release {repo.lower()}"
        kept = self._cached(key, HOUR)
        if kept == {}:  # Kept for a repository with no release.
            return None
        if _fits(kept, RELEASE):
            return kept
        response = self._api(f"/repos/{repo}/releases/latest")
        if response.status_code == 404:
            self._keep(key, {})
            return None
        _ensure_ok(response)
        release = response.json()
        self._keep(key, _pick(release, RELEASE))
        return release

    def latest_tag(self, repo: str) -> str | None:
        """The latest release's tag from where github.com redirects, which takes no API request;
        None when there is no release. Never sends the token. GitHubError for any other answer."""
        where = f"{GIT}/{repo}/releases/latest"
        for _ in range(3):  # A renamed repository first redirects to the same page of its new name.
            response = self.http.get(where, follow_redirects=False)
            where = response.headers.get("location", "") if response.is_redirect else ""
            path = unquote(urlsplit(where).path)
            if not (where.startswith(f"{GIT}/") and path.endswith("/releases/latest")):
                break
        if path.endswith("/releases"):
            return None
        if "/releases/tag/" in path:
            return path.split("/releases/tag/", 1)[1]
        limit = " (a rate limit)" if response.status_code == 429 else ""
        raise GitHubError(
            f"github.com answered HTTP {response.status_code}{limit} when asked for its latest release"
        )

    def tree(self, repo: str, revision: str) -> tuple[list[str], bool]:
        """Paths of the readable files at this revision, and whether GitHub cut the list.
        Kept only by full commit, so it can never be out of date."""
        key = f"tree {repo.lower()} {revision}" if COMMIT.fullmatch(revision) else ""
        kept = self._cached(key, cache.DAY) if key else None
        if _fits(kept, TREE):
            return kept["paths"], kept["truncated"]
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
        truncated = bool(body.get("truncated"))
        if key:
            self._keep(key, {"paths": paths, "truncated": truncated})
        return paths, truncated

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


def _pick(value: object, shape: object) -> object:
    """Only the fields in shape: all a cache keeps."""
    if isinstance(shape, dict):
        value = value or {}
        return {name: _pick(value.get(name), kind) for name, kind in shape.items()}
    if isinstance(shape, list):
        return [_pick(item, shape[0]) for item in value or []]
    return value


def _fits(value: object, shape: object) -> bool:
    if isinstance(shape, dict):
        return isinstance(value, dict) and all(
            _fits(value.get(name), kind) for name, kind in shape.items()
        )
    if isinstance(shape, list):
        return isinstance(value, list) and all(_fits(item, shape[0]) for item in value)
    return isinstance(value, shape)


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
