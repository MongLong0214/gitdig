import functools
import re

import pytest

from gitdig import device

MAC = {"os": "macos", "version": "26.3", "chip": "arm64", "memory_gb": 24.0, "gpu": "apple"}
LINUX = {"os": "linux", "version": None, "chip": "x86_64", "memory_gb": 15.6, "gpu": None}
PLAY_PY = "def play(path):\n    decode_flac(path)\n"
PLAYER_README = (
    "# player\n"
    "Plays music files.\n"
    "## Requirements\n"
    "- macOS 13 or later, or Windows 10 and up\n"
    "- Apple silicon or Intel\n"
    "- 8 GB of RAM\n"
    "- Python 3.11 for plugins\n"
)
PUBLISHED = "Published requirements only: gitdig did not run anything or measure speed."


def this(monkeypatch, facts: dict | None) -> list[int]:
    """This computer as these facts, or None when reading it must fail. Returns each read."""
    reads = []

    def read() -> dict:
        reads.append(1)
        assert facts is not None, "gitdig read this computer"
        return dict(facts)

    monkeypatch.setattr(device, "facts", read)
    return reads


def requirement(what: str, needs: object, quote: str, path: str = "README.md") -> dict:
    return {"what": what, "needs": needs, "path": path, "quote": quote}


def repository(name: str, sha: str, *requires: dict, status: str = "met") -> dict:
    return {
        "name": name,
        "revision": sha,
        "release": "",
        "kind": "app",
        "gets": "Plays music files.",
        "catch": "None.",
        "start": "Run player",
        "checks": [
            {
                "number": 1,
                "status": status,
                "reason": "Shown.",
                "path": "src/play.py",
                "quote": "decode_flac(path)",
            }
        ],
        "requires": list(requires),
    }


def session(*repositories: dict, device: object = "this") -> dict:
    data = {"must_haves": ["Plays FLAC"], "repositories": list(repositories)}
    if device is not None:
        data["device"] = device
    return data


def app(world, name: str, readme: str) -> str:
    return world.add_repo(name, {"README.md": readme, "src/play.py": PLAY_PY})


def readme_link(name: str, sha: str, line: int) -> str:
    return f"https://github.com/{name}/blob/{sha}/README.md?plain=1#L{line}-L{line}"


def documented(name: str, sha: str, line: int) -> str:
    return f"{readme_link(name, sha, line)} (documentation says so)"


def test_an_app_whose_documented_support_matches(world, run, monkeypatch):
    reads = this(monkeypatch, MAC)
    sha = app(world, "acme/player", PLAYER_README)
    player = repository(
        "acme/player",
        sha,
        requirement("os", {"macos": "13", "windows": "10"}, "macOS 13 or later, or Windows 10"),
        requirement("chip", ["arm64", "x86_64"], "Apple silicon or Intel"),
        requirement("memory", 8, "8 GB of RAM"),
        requirement("other", "Python 3.11 for plugins", "Python 3.11 for plugins"),
    )

    code, out, err = run("check", stdin=session(player))

    assert code == 0
    link = functools.partial(documented, "acme/player", sha)
    assert out == (
        "Fits: acme/player\n"
        "https://github.com/acme/player\n"
        "Plays music files.\n"
        "\n"
        "Kind: app\n"
        "Catch: None.\n"
        "Start: Run player\n"
        "\n"
        "Must-haves:\n"
        "  met      Plays FLAC: Shown.\n"
        f"           https://github.com/acme/player/blob/{sha}/src/play.py#L2-L2\n"
        "\n"
        "Runs on this computer (macOS 26.3, Apple silicon, 24 GB)?\n"
        f"  matches   Needs macOS 13 or Windows 10: {link(4)}\n"
        f"  matches   Needs an arm64 or x86_64 chip: {link(5)}\n"
        f"  matches   Needs 8 GB of memory: {link(6)}\n"
        f"  unknown   Python 3.11 for plugins (gitdig does not check this): {link(7)}\n"
        "\n"
        f"{PUBLISHED}\n"
    )
    assert err == ""
    assert reads == [1]
    assert not world.sent("api.github.com")


def test_a_binary_that_conflicts_by_system_and_by_chip_on_linux(world, run, monkeypatch):
    this(monkeypatch, LINUX)
    mac = app(world, "acme/mactool", "# mactool\nRuns on macOS 12 and Windows 10.\n")
    arm = app(world, "acme/armtool", "# armtool\nLinux builds for arm64 only.\n")
    first = repository(
        "acme/mactool",
        mac,
        requirement("os", {"macos": "12", "windows": "10"}, "Runs on macOS 12 and Windows 10."),
    )
    second = repository(
        "acme/armtool",
        arm,
        requirement("os", {"linux": ""}, "Linux builds"),
        requirement("chip", ["arm64"], "for arm64 only"),
    )

    code, out, err = run("check", stdin=session(first, second))

    assert code == 0
    header = "Runs on this computer (Linux, x86_64, 15.6 GB)?"
    assert out.split("Must-haves:\n")[1] == (
        "  met      Plays FLAC: Shown.\n"
        f"           https://github.com/acme/mactool/blob/{mac}/src/play.py#L2-L2\n"
        "\n"
        f"{header}\n"
        f"  conflicts Needs macOS 12 or Windows 10: {readme_link('acme/mactool', mac, 2)}"
        " (documentation says so)\n"
        "  Not stated in what was read: chip, memory\n"
        "\n"
        "Also read:\n"
        "  acme/armtool: Fits. Plays music files.\n"
        "    met      Plays FLAC: Shown.\n"
        f"             https://github.com/acme/armtool/blob/{arm}/src/play.py#L2-L2\n"
        f"    {header}\n"
        f"      matches   Needs Linux: {readme_link('acme/armtool', arm, 2)}"
        " (documentation says so)\n"
        f"      conflicts Needs an arm64 chip: {readme_link('acme/armtool', arm, 2)}"
        " (documentation says so)\n"
        "      Not stated in what was read: memory\n"
        "\n"
        f"{PUBLISHED}\n"
    )
    assert err == ""


def test_a_requirement_the_docs_leave_out_is_named_but_gpu_is_not(world, run, monkeypatch):
    this(monkeypatch, MAC)
    sha = app(world, "acme/player", PLAYER_README)
    player = repository(
        "acme/player",
        sha,
        requirement("os", {"macos": "13", "windows": "10"}, "macOS 13 or later"),
        requirement("chip", ["arm64", "x86_64"], "Apple silicon or Intel"),
    )

    _, out, _ = run("check", stdin=session(player))

    block = out.split("Runs on this computer (macOS 26.3, Apple silicon, 24 GB)?\n")[1]
    assert block.splitlines()[2:] == ["  Not stated in what was read: memory", "", PUBLISHED]

    player["requires"] = []
    _, out, _ = run("check", stdin=session(player))
    assert "\n  Not stated in what was read: os, chip, memory\n" in out


def test_another_device_is_compared_and_this_computer_is_never_read(world, run, monkeypatch):
    reads = this(monkeypatch, None)
    readme = (
        "# studio\n"
        "## System requirements\n"
        "Windows 10 or macOS 13\n"
        "16 GB of memory\n"
        "An NVIDIA graphics card\n"
        "Python 3.11\n"
        "A running Docker daemon\n"
    )
    sha = app(world, "acme/studio", readme)
    studio = repository(
        "acme/studio",
        sha,
        requirement("os", {"windows": "10", "macos": "13"}, "Windows 10 or macOS 13"),
        requirement("memory", 16, "16 GB of memory"),
        requirement("gpu", ["nvidia"], "An NVIDIA graphics card"),
        requirement("other", "Python 3.11", "Python 3.11"),
        requirement("other", "A running Docker daemon", "A running Docker daemon"),
    )
    laptop = {"os": "windows", "version": "11", "chip": "x86_64", "memory_gb": 8}

    code, out, err = run("check", stdin=session(studio, device=laptop))

    assert code == 0
    link = functools.partial(documented, "acme/studio", sha)
    assert out.split("#L2-L2\n\n")[1] == (
        "Runs on Windows 11, x86_64, 8 GB?\n"
        f"  matches   Needs Windows 10 or macOS 13: {link(3)}\n"
        f"  conflicts Needs 16 GB of memory: {link(4)}\n"
        f"  unknown   Needs an NVIDIA GPU (GPU not given): {link(5)}\n"
        f"  unknown   Python 3.11 (gitdig does not check this): {link(6)}\n"
        f"  unknown   A running Docker daemon (gitdig does not check this): {link(7)}\n"
        "  Not stated in what was read: chip\n"
        "\n"
        f"{PUBLISHED}\n"
    )
    assert err == ""
    assert reads == []


@pytest.mark.parametrize(
    ("named", "needs", "compared"),
    [
        ({"os": "macos", "version": "13"}, {"macos": "13.4"}, "unknown   Needs macOS 13.4 (macOS"),
        ({"os": "macos", "version": "13.4"}, {"macos": "13"}, "matches   Needs macOS 13: "),
        ({"os": "macos", "version": "9.2"}, {"macos": "10"}, "conflicts Needs macOS 10: "),
        ({"os": "windows", "version": "10"}, {"windows": "11"}, "conflicts Needs Windows 11: "),
    ],
)
def test_versions_compare_as_numbers_part_by_part(named, needs, compared, world, run, monkeypatch):
    this(monkeypatch, None)
    sha = app(world, "acme/player", PLAYER_README)
    player = repository("acme/player", sha, requirement("os", needs, "# player"))

    _, out, _ = run("check", stdin=session(player, device=named))

    assert f"\n  {compared}" in out
    if compared.startswith("unknown"):
        assert "(macOS version known only as 13): https://" in out


def test_facts_this_computer_cannot_give_are_unknown(world, run, monkeypatch):
    this(monkeypatch, dict.fromkeys(MAC))
    sha = app(world, "acme/player", PLAYER_README)
    player = repository(
        "acme/player",
        sha,
        requirement("os", {"macos": "13", "windows": "10"}, "macOS 13 or later"),
        requirement("chip", ["arm64"], "Apple silicon"),
        requirement("memory", 8, "8 GB of RAM"),
        requirement("gpu", ["apple"], "Apple silicon"),
    )

    code, out, err = run("check", stdin=session(player))

    assert code == 0
    lines = out.split("Runs on this computer?\n")[1].splitlines()
    assert [line.split(": https://")[0] for line in lines[:4]] == [
        "  unknown   Needs macOS 13 or Windows 10 (gitdig could not read this computer's system)",
        "  unknown   Needs an arm64 chip (gitdig could not read this computer's chip)",
        "  unknown   Needs 8 GB of memory (gitdig could not read this computer's memory)",
        "  unknown   Needs an Apple GPU (gitdig could not read this computer's GPU)",
    ]
    assert out.splitlines()[0] == "Fits: acme/player"
    assert err == ""

    this(monkeypatch, dict.fromkeys(MAC) | {"os": "macos"})
    _, out, _ = run("check", stdin=session(player))
    assert (
        "Runs on this computer (macOS)?\n"
        "  unknown   Needs macOS 13 or Windows 10 (gitdig could not read this computer's "
        "macOS version): https://" in out
    )


def test_a_requirement_quote_not_in_the_source_is_unknown_without_a_link(world, run, monkeypatch):
    this(monkeypatch, MAC)
    sha = app(world, "acme/player", PLAYER_README)
    player = repository(
        "acme/player",
        sha,
        requirement("os", {"macos": "14"}, "macOS 14 or later"),
        requirement("memory", 8, "8 GB of RAM"),
    )

    code, out, err = run("check", stdin=session(player))

    assert code == 0
    assert (
        "  unknown   Needs macOS 14 (quote not found in the source)\n"
        f"  matches   Needs 8 GB of memory: {readme_link('acme/player', sha, 6)}" in out
    )
    assert "#L4-L4" not in out
    assert out.splitlines()[0] == "Fits: acme/player"
    assert err == (
        "acme/player, requirement (Needs macOS 14): quote not found in README.md, so it is now "
        f"unknown. Copy it again from gitdig read acme/player@{sha} README.md\n"
    )


def test_an_intel_only_mac_app_may_run_through_rosetta(world, run, monkeypatch):
    this(monkeypatch, MAC)
    sha = app(world, "acme/legacy", "# legacy\nRequires an Intel Mac (x86_64).\n")
    legacy = repository(
        "acme/legacy",
        sha,
        requirement("os", {"macos": ""}, "Requires an Intel Mac"),
        requirement("chip", ["x86_64"], "Intel Mac (x86_64)"),
    )

    _, out, _ = run("check", stdin=session(legacy))

    link = f"{readme_link('acme/legacy', sha, 2)} (documentation says so)"
    assert (
        "Runs on this computer (macOS 26.3, Apple silicon, 24 GB)?\n"
        f"  matches   Needs macOS: {link}\n"
        "  unknown   Needs an x86_64 chip (built for Intel; it may run through Rosetta): "
        f"{link}\n" in out
    )

    this(monkeypatch, LINUX | {"chip": "arm64"})
    _, out, _ = run("check", stdin=session(legacy))
    assert f"  conflicts Needs an x86_64 chip: {link}\n" in out


def without_device(out: str) -> list[str]:
    device_line = re.compile(
        r"\s*(Runs on |matches   |unknown   |conflicts |Not stated in what was read|Published )"
    )
    return [line for line in out.splitlines() if line and not device_line.match(line)]


def test_a_conflict_changes_neither_the_verdict_nor_the_order(world, run, monkeypatch):
    this(monkeypatch, MAC)
    player = app(world, "acme/player", PLAYER_README + "- 64 GB of RAM for large libraries\n")
    other = app(world, "acme/other", "# other\nWindows only.\n")
    windows_only = requirement("os", {"windows": "10"}, "Windows only.")
    fits = repository("acme/player", player, requirement("memory", 64, "64 GB of RAM"))
    unsure = repository("acme/other", other, windows_only, status="unknown")
    plain = [{key: value for key, value in r.items() if key != "requires"} for r in (unsure, fits)]

    _, before, _ = run("check", stdin=session(*plain, device=None))
    _, after, _ = run("check", stdin=session(unsure, fits))

    assert "conflicts Needs 64 GB of memory" in after
    assert "conflicts Needs Windows 10" in after
    assert after.splitlines()[0] == "Fits: acme/player"
    assert without_device(after) == [line for line in before.splitlines() if line]
    assert "Runs on" not in before and PUBLISHED not in before


def _repo(session: dict) -> dict:
    return session["repositories"][0]


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        (
            lambda v: v.pop("device"),
            'repositories[0].requires is [{"what": "os", "needs": {"macos": "13"}, "path": '
            '"README.md", "quote": "macO...; expected it only with a top-level "device".',
        ),
        (
            lambda v: v.update(device="that"),
            'device is "that"; expected "this" or an object with any of os, version, chip, '
            "memory_gb, gpu.",
        ),
        (lambda v: v.update(device={}), 'device is {}; expected "this" or an object'),
        (
            lambda v: v.update(device={"os": "ios"}),
            'device.os is "ios"; expected "macos", "windows" or "linux".',
        ),
        (
            lambda v: v.update(device={"os": "macos", "ram": 16}),
            "device.ram is not a field; expected only os, version, chip, memory_gb, gpu.",
        ),
        (
            lambda v: v.update(device={"version": "13.4"}),
            'device.version is "13.4"; expected it only together with device.os.',
        ),
        (
            lambda v: v.update(device={"os": "macos", "version": "13 beta"}),
            'device.version is "13 beta"; expected a version such as "13.4".',
        ),
        (
            lambda v: v.update(device={"memory_gb": True}),
            "device.memory_gb is true; expected a number of GB.",
        ),
        (
            lambda v: _repo(v).update(requires=_repo(v)["requires"] * 7),
            "expected a list of zero to six requirements.",
        ),
        (
            lambda v: _repo(v)["requires"][0].update(what="ram"),
            'repositories[0].requires[0].what is "ram"; expected "os", "chip", "memory", "gpu" '
            'or "other".',
        ),
        (
            lambda v: _repo(v)["requires"].append(requirement("os", {"macos": ""}, "# player")),
            'repositories[0].requires[1].what is "os"; expected a different one from '
            'requires[0], or "other".',
        ),
        (
            lambda v: _repo(v)["requires"].append(requirement("chip", "arm64", "# player")),
            'repositories[0].requires[1].needs is "arm64"; expected a list of "arm64", "x86_64" '
            "or both.",
        ),
        (
            lambda v: _repo(v)["requires"].append(requirement("gpu", ["amd", "amd"], "# player")),
            'requires[1].needs is ["amd", "amd"]; expected a list of one or more of "nvidia", '
            '"apple" and "amd".',
        ),
        (
            lambda v: _repo(v)["requires"].append(requirement("memory", "16 GB", "# player")),
            'requires[1].needs is "16 GB"; expected a number of GB.',
        ),
        (
            lambda v: _repo(v)["requires"][0].update(needs={}),
            "repositories[0].requires[0].needs is {}; expected an object of systems",
        ),
        (
            lambda v: _repo(v)["requires"][0].update(needs={"ios": ""}),
            "repositories[0].requires[0].needs.ios is not a field; expected only macos, "
            "windows, linux.",
        ),
        (
            lambda v: _repo(v)["requires"][0].update(needs={"linux": "22.04"}),
            'requires[0].needs.linux is "22.04"; expected "", since Linux versions differ by '
            "distribution.",
        ),
        (
            lambda v: _repo(v)["requires"][0].update(needs={"macos": 13}),
            'requires[0].needs.macos is 13; expected "" for any version, or the lowest, such '
            'as "13".',
        ),
        (
            lambda v: _repo(v)["requires"][0].update(quote=""),
            'repositories[0].requires[0].quote is ""; expected a non-empty string.',
        ),
        (
            lambda v: _repo(v)["requires"][0].pop("path"),
            "repositories[0].requires[0].path is missing.",
        ),
    ],
)
def test_a_bad_device_or_requirement_is_refused_naming_its_field(
    change, refusal, world, run, monkeypatch
):
    reads = this(monkeypatch, MAC)
    sha = app(world, "acme/player", PLAYER_README)
    data = session(
        repository("acme/player", sha, requirement("os", {"macos": "13"}, "macOS 13 or later"))
    )
    change(data)

    code, out, err = run("check", stdin=data)

    assert code == 1
    assert out == ""
    assert err.startswith("gitdig check refused the input: ")
    assert refusal in err
    assert not world.requests
    assert reads == []


def test_the_other_shapes_refuse_a_device_and_requirements(world, captions, run, monkeypatch):
    reads = this(monkeypatch, MAC)
    job = {
        "job": "Play music",
        "name": "acme/captions",
        "revision": captions,
        "kind": "app",
        "gets": "Plays.",
        "catch": "None.",
        "path": "README.md",
        "quote": "# captions",
    }
    current = {"name": "acme/captions", "revision": captions, "kind": "app", "gets": "Plays."}
    claim = {"says": "Faster.", "evidence": []}
    alternative = {
        **current,
        "name": "acme/other",
        "release": "",
        "start": "Run it.",
        "better": "unknown",
        "gain": claim,
        "loss": claim,
        "blocker": claim,
    }
    comparison = {"current": current, "reason": "Slow.", "alternatives": [alternative]}

    for data, refusal in [
        (
            {"topic": "Music", "jobs": [job], "device": "this"},
            "device is not a field; expected only topic, jobs.",
        ),
        (comparison | {"device": "this"}, "device is not a field; expected only current,"),
        (
            comparison | {"alternatives": [alternative | {"requires": []}]},
            "alternatives[0].requires is not a field; expected only name, revision, release,",
        ),
    ]:
        code, out, err = run("check", stdin=data)
        assert (code, out) == (1, "")
        assert refusal in err
    assert not world.requests
    assert reads == []


def test_facts_about_this_computer_are_read_without_raising():
    facts = device.facts()

    assert list(facts) == ["os", "version", "chip", "memory_gb", "gpu"]
    assert facts["os"] in ("macos", "windows", "linux", None)
    assert facts["chip"] in ("arm64", "x86_64", None)
    assert facts["gpu"] in ("apple", "nvidia", None)
    assert facts["memory_gb"] is None or facts["memory_gb"] > 0
