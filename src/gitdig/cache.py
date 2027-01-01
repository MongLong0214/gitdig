"""Answers GitHub gave without a token, kept a while in the system temporary directory (the one
place Codex's sandbox lets a command write), so reading a project again does not spend the 60
API requests an hour GitHub allows. Any problem here means no cache, never an error."""

import contextlib
import json
import os
import stat
import tempfile
import time
from hashlib import sha256
from pathlib import Path

DAY = 24 * 60 * 60


def get(key: str, max_age: float) -> object:
    """What put kept under key less than max_age seconds ago, else None."""
    folder = _folder()
    if folder is None:
        return None
    try:
        entry = json.loads(_path(folder, key).read_text(encoding="utf-8"))
        if entry["key"] == key and 0 <= time.time() - entry["saved"] < max_age:
            return entry["value"]
    except (OSError, ValueError, KeyError, TypeError):
        pass  # Missing or damaged: as if never kept.
    return None


def put(key: str, value: object) -> None:
    folder = _folder()
    if folder is None:
        return
    now = time.time()
    with contextlib.suppress(OSError):
        for old in folder.iterdir():
            if now - old.lstat().st_mtime > DAY:
                old.unlink()
    try:
        handle, temporary = tempfile.mkstemp(dir=folder, suffix=".tmp")
    except OSError:
        return
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump({"key": key, "saved": now, "value": value}, file)
        os.replace(temporary, _path(folder, key))
    except (OSError, TypeError, ValueError):
        with contextlib.suppress(OSError):
            os.unlink(temporary)


def _folder() -> Path | None:
    """This user's folder, or None when it is a symlink, someone else's or open to others."""
    try:
        uid = os.getuid()
        folder = Path(tempfile.gettempdir()) / f"gitdig-{uid}"
        folder.mkdir(mode=0o700, exist_ok=True)
        info = folder.lstat()
    except (OSError, AttributeError):  # AttributeError: no os.getuid on Windows.
        return None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_mode & 0o077:
        return None
    return folder


def _path(folder: Path, key: str) -> Path:
    return folder / f"{sha256(key.encode()).hexdigest()}.json"
