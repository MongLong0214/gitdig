from pathlib import Path

CLAUDE = ".claude/skills/gitdig/SKILL.md"
CODEX = ".agents/skills/gitdig/SKILL.md"


def on_path(tmp_path: Path, name: str) -> None:
    program = tmp_path / "bin" / name
    program.write_text("#!/bin/sh\n")
    program.chmod(0o755)


def files(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


def test_claude_code_alone(isolated, skill, run):
    (isolated / ".claude").mkdir()

    code, out, err = run("setup")

    assert code == 0
    assert files(isolated) == [CLAUDE]
    assert (isolated / CLAUDE).read_text() == skill
    assert (
        out
        == f"Claude Code: wrote {isolated / CLAUDE}\n  Start a new session and type /gitdig <need>\n"
    )
    assert err == ""


def test_claude_code_in_its_config_dir(isolated, tmp_path, skill, run, monkeypatch):
    config = tmp_path / "claude-config"
    config.mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))

    code, _, _ = run("setup")

    assert code == 0
    assert files(config) == ["skills/gitdig/SKILL.md"]
    assert files(isolated) == []


def test_codex_alone(isolated, tmp_path, skill, run):
    on_path(tmp_path, "codex")

    code, out, _ = run("setup")

    assert code == 0
    assert files(isolated) == [CODEX]
    assert (isolated / CODEX).read_text() == skill
    assert "Start a new session and type $gitdig <need>" in out
    assert "Claude" not in out


def test_codex_found_by_its_home(isolated, tmp_path, skill, run, monkeypatch):
    (tmp_path / "codex-home").mkdir()
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))

    code, _, _ = run("setup")

    assert code == 0
    assert files(isolated) == [CODEX]
    assert files(tmp_path / "codex-home") == []


def test_both_tools_and_a_second_run_updates(isolated, tmp_path, skill, run):
    on_path(tmp_path, "claude")
    (isolated / ".codex").mkdir()

    assert run("setup")[0] == 0
    for path in (CLAUDE, CODEX):
        (isolated / path).write_text("an older skill")
    code, out, _ = run("setup")

    assert code == 0
    assert files(isolated) == [CODEX, CLAUDE]
    assert all((isolated / path).read_text() == skill for path in (CLAUDE, CODEX))
    assert str(isolated / CLAUDE) in out and str(isolated / CODEX) in out


def test_neither_tool(isolated, skill, run):
    code, out, err = run("setup")

    assert code == 1
    assert out == ""
    assert "Found neither Claude Code nor Codex here, so nothing was written." in err
    assert files(isolated) == []
