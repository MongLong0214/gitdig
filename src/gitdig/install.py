"""gitdig setup: copy the packaged skill into Claude Code and Codex. Nothing else is changed."""

import os
import shutil
from importlib.resources import files
from pathlib import Path

from gitdig.github import Problem

SKILL = files("gitdig") / "skill" / "SKILL.md"


def setup() -> str:
    try:
        skill = SKILL.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise Problem("This copy of gitdig has no skill file inside. Reinstall gitdig.") from None
    home = Path.home()
    claude = Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude").expanduser()
    codex = os.environ.get("CODEX_HOME")
    tools = []
    if claude.is_dir() or shutil.which("claude"):
        tools.append(("Claude Code", claude / "skills", "/gitdig <need>"))
    if (
        (codex and Path(codex).expanduser().is_dir())
        or (home / ".codex").is_dir()
        or shutil.which("codex")
    ):
        tools.append(("Codex", home / ".agents" / "skills", "$gitdig <need>"))
    if not tools:
        raise Problem(
            "Found neither Claude Code nor Codex here, so nothing was written. "
            "Install one of them, then run gitdig setup again."
        )
    lines = []
    for tool, skills, start in tools:
        path = skills / "gitdig" / "SKILL.md"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(skill, encoding="utf-8")
        except OSError as error:
            raise Problem(f"Could not write {path}: {error.strerror}.") from None
        lines.append(f"{tool}: wrote {path}\n  Start a new session and type {start}")
    return "\n".join(lines)
