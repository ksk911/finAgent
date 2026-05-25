"""Unit tests for scripts/install_arth_agent.py.

Covers:
- Reads template + customInstructions from agent/<name>/.
- Substitutes sentinels (__FROM_FILE__, __PYTHON_PATH__, __DB_PATH__).
- Writes a fresh ~/.kiro/agents/<name>.json when none exists.
- Leaves an already-correct file untouched (idempotent).
- Rewrites a stale file when the template or instructions change.
- Refuses to write outside ~/.kiro/agents/.
- Rejects unknown agent names and missing arguments at the CLI.

Validates: Requirement 13.1, 13.2
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

# The installer lives in scripts/, not in the finagent package.
_scripts_dir = Path(__file__).resolve().parent.parent.parent.parent / "scripts"
sys.path.insert(0, str(_scripts_dir))

from install_arth_agent import (  # noqa: E402
    _build_agent_config,
    _configs_match,
    _validate_agents_dir,
    _write_config,
    main,
)


# ── Fixtures ───────────────────────────────────────────────────────────────


@pytest.fixture
def fake_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Set up a fake home directory and rebind module-level ~/.kiro path."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))
    # _HOME_AGENTS_DIR was computed at import time using the real Path.home().
    # Rebind it to the fake home so main() writes inside our tmp tree.
    monkeypatch.setattr(
        "install_arth_agent._HOME_AGENTS_DIR",
        home / ".kiro" / "agents",
    )
    return home


@pytest.fixture
def agents_dir(fake_home: Path) -> Path:
    """Create and return the fake ~/.kiro/agents/ directory."""
    d = fake_home / ".kiro" / "agents"
    d.mkdir(parents=True)
    return d


@pytest.fixture
def fake_agent_src(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create a fake agent/ source tree with arth and arth-test subdirs.

    Both subdirs get a minimal agent.json template plus a soul.md and empty
    skills/ + steering/ folders. Tests can mutate the contents to exercise
    specific substitution and diff behavior without touching the real agent/
    directory.
    """
    src_root = tmp_path / "agent"
    for name in ("arth", "arth-test"):
        agent_dir = src_root / name
        agent_dir.mkdir(parents=True)
        (agent_dir / "skills").mkdir()
        (agent_dir / "steering").mkdir()
        (agent_dir / "agent.json").write_text(json.dumps({
            "name": name,
            "description": f"{name} test agent",
            "model": "claude-sonnet-4.6",
            "customInstructions": "__FROM_FILE__",
            "mcpServers": {
                "arth-tools": {
                    "command": "__PYTHON_PATH__",
                    "args": ["-m", "finagent.mcp_server"],
                    "env": {"ARTH_DB_PATH": "__DB_PATH__"},
                },
            },
            "resources": [
                "file://__AGENT_DIR__/steering/**/*.md",
                "skill://__AGENT_DIR__/skills/*/SKILL.md",
            ],
        }, indent=2))
        (agent_dir / "soul.md").write_text(
            f"Hello, I am {name}.\n"
        )

    monkeypatch.setattr("install_arth_agent._AGENT_SRC_ROOT", src_root)
    return src_root


@pytest.fixture
def deterministic_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin the Python and DB paths so test output is reproducible."""
    monkeypatch.setattr(
        "install_arth_agent._resolve_python_path",
        lambda: "/usr/bin/python3",
    )
    monkeypatch.setattr(
        "install_arth_agent._resolve_db_path",
        lambda: "/data/finagent.db",
    )


# ── Tests: _build_agent_config & substitution ──────────────────────────────


class TestBuildAgentConfig:
    """Reading + substitution behavior."""

    def test_substitutes_python_path(
        self, fake_agent_src: Path, deterministic_paths: None
    ) -> None:
        config = _build_agent_config("arth")
        assert config["mcpServers"]["arth-tools"]["command"] == "/usr/bin/python3"

    def test_substitutes_db_path(
        self, fake_agent_src: Path, deterministic_paths: None
    ) -> None:
        config = _build_agent_config("arth")
        env = config["mcpServers"]["arth-tools"]["env"]
        assert env["ARTH_DB_PATH"] == "/data/finagent.db"

    def test_embeds_custom_instructions_from_file(
        self, fake_agent_src: Path, deterministic_paths: None
    ) -> None:
        config = _build_agent_config("arth")
        assert config["customInstructions"] == "Hello, I am arth."

    def test_strips_trailing_newline_from_instructions(
        self, fake_agent_src: Path, deterministic_paths: None
    ) -> None:
        # File has trailing \n by default; ensure it's stripped.
        instr = (fake_agent_src / "arth" / "soul.md").read_text()
        assert instr.endswith("\n")
        config = _build_agent_config("arth")
        assert not config["customInstructions"].endswith("\n")

    def test_preserves_other_fields_unchanged(
        self, fake_agent_src: Path, deterministic_paths: None
    ) -> None:
        config = _build_agent_config("arth")
        assert config["name"] == "arth"
        assert config["model"] == "claude-sonnet-4.6"
        assert config["mcpServers"]["arth-tools"]["args"] == [
            "-m", "finagent.mcp_server",
        ]

    def test_arth_test_uses_its_own_source(
        self, fake_agent_src: Path, deterministic_paths: None
    ) -> None:
        config = _build_agent_config("arth-test")
        assert config["name"] == "arth-test"
        assert config["customInstructions"] == "Hello, I am arth-test."

    def test_substitutes_agent_dir_in_resources(
        self, fake_agent_src: Path, deterministic_paths: None
    ) -> None:
        config = _build_agent_config("arth")
        agent_dir = str((fake_agent_src / "arth").resolve())

        assert config["resources"] == [
            f"file://{agent_dir}/steering/**/*.md",
            f"skill://{agent_dir}/skills/*/SKILL.md",
        ]

    def test_agent_dir_is_absolute(
        self, fake_agent_src: Path, deterministic_paths: None
    ) -> None:
        """resources globs must use absolute paths so kiro-cli resolves them
        regardless of cwd."""
        config = _build_agent_config("arth")
        for resource in config["resources"]:
            scheme, _, rest = resource.partition("://")
            assert rest.startswith("/"), (
                f"resource path is not absolute: {resource}"
            )

    def test_missing_template_exits_with_error(
        self, fake_agent_src: Path, deterministic_paths: None
    ) -> None:
        (fake_agent_src / "arth" / "agent.json").unlink()
        with pytest.raises(SystemExit) as exc_info:
            _build_agent_config("arth")
        assert exc_info.value.code == 1

    def test_missing_instructions_exits_with_error(
        self, fake_agent_src: Path, deterministic_paths: None
    ) -> None:
        (fake_agent_src / "arth" / "soul.md").unlink()
        with pytest.raises(SystemExit) as exc_info:
            _build_agent_config("arth")
        assert exc_info.value.code == 1


# ── Tests: _write_config (idempotent write) ────────────────────────────────


class TestWriteFreshConfig:
    """Writes a fresh config when none exists."""

    def test_creates_file_when_missing(self, agents_dir: Path) -> None:
        config = {"name": "arth", "model": "claude-sonnet-4.6"}
        out_path = agents_dir / "arth.json"

        assert not out_path.exists()
        wrote = _write_config(out_path, config)

        assert wrote is True
        assert out_path.exists()
        written = json.loads(out_path.read_text())
        assert written == config

    def test_creates_parent_directories(self, fake_home: Path) -> None:
        # Don't pre-create agents_dir — let _write_config handle it
        config = {"name": "arth"}
        out_path = fake_home / ".kiro" / "agents" / "arth.json"

        wrote = _write_config(out_path, config)

        assert wrote is True
        assert out_path.exists()


class TestIdempotentNoChange:
    """Leaves an already-correct file untouched."""

    def test_does_not_rewrite_matching_config(self, agents_dir: Path) -> None:
        config = {"name": "arth", "x": 1}
        out_path = agents_dir / "arth.json"

        _write_config(out_path, config)
        mtime_before = out_path.stat().st_mtime

        # Small delay so mtime would differ if rewritten
        time.sleep(0.01)
        wrote = _write_config(out_path, config)

        assert wrote is False
        assert out_path.stat().st_mtime == mtime_before

    def test_configs_match_ignores_key_order(self) -> None:
        a = {"name": "arth", "model": "claude-sonnet-4.6", "tools": ["@arth-tools"]}
        b = {"tools": ["@arth-tools"], "name": "arth", "model": "claude-sonnet-4.6"}
        assert _configs_match(a, b) is True

    def test_configs_match_detects_difference(self) -> None:
        a = {"name": "arth", "model": "claude-sonnet-4.6"}
        b = {"name": "arth", "model": "claude-opus-4"}
        assert _configs_match(a, b) is False

    def test_main_exits_zero_when_already_correct(
        self,
        fake_home: Path,
        fake_agent_src: Path,
        deterministic_paths: None,
        capsys: pytest.CaptureFixture,
    ) -> None:
        # First run installs
        assert main(["arth"]) == 0
        # Second run is a no-op
        assert main(["arth"]) == 0

        captured = capsys.readouterr()
        assert "already up to date" in captured.out


class TestRewriteStaleConfig:
    """Rewrites a stale file when the source changes."""

    def test_overwrites_when_python_path_differs(
        self,
        fake_home: Path,
        fake_agent_src: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(
            "install_arth_agent._resolve_db_path",
            lambda: "/data/finagent.db",
        )
        monkeypatch.setattr(
            "install_arth_agent._resolve_python_path",
            lambda: "/old/python",
        )
        assert main(["arth"]) == 0

        # Simulate a venv path change between deploys
        monkeypatch.setattr(
            "install_arth_agent._resolve_python_path",
            lambda: "/new/python",
        )
        assert main(["arth"]) == 0

        out_path = fake_home / ".kiro" / "agents" / "arth.json"
        written = json.loads(out_path.read_text())
        assert written["mcpServers"]["arth-tools"]["command"] == "/new/python"

    def test_overwrites_when_instructions_change(
        self,
        fake_home: Path,
        fake_agent_src: Path,
        deterministic_paths: None,
    ) -> None:
        assert main(["arth"]) == 0

        # Simulate a soul.md edit between deploys
        (fake_agent_src / "arth" / "soul.md").write_text(
            "Updated instructions.\n"
        )
        assert main(["arth"]) == 0

        out_path = fake_home / ".kiro" / "agents" / "arth.json"
        written = json.loads(out_path.read_text())
        assert written["customInstructions"] == "Updated instructions."

    def test_overwrites_corrupt_json(
        self,
        fake_home: Path,
        agents_dir: Path,
        fake_agent_src: Path,
        deterministic_paths: None,
    ) -> None:
        out_path = agents_dir / "arth.json"
        out_path.write_text("this is not valid json {{{")

        assert main(["arth"]) == 0
        written = json.loads(out_path.read_text())
        assert written["name"] == "arth"


# ── Tests: directory safety ────────────────────────────────────────────────


class TestRefuseWriteOutsideAgentsDir:
    """Refuses to write outside ~/.kiro/agents/."""

    def test_rejects_path_outside_kiro_agents(self, fake_home: Path) -> None:
        bad_dir = fake_home / "somewhere" / "else"
        bad_dir.mkdir(parents=True)

        with pytest.raises(SystemExit) as exc_info:
            _validate_agents_dir(bad_dir)
        assert exc_info.value.code == 1

    def test_rejects_traversal_attack(self, fake_home: Path) -> None:
        bad_dir = fake_home / ".kiro" / "agents" / ".." / ".." / "etc"
        bad_dir.mkdir(parents=True, exist_ok=True)

        with pytest.raises(SystemExit) as exc_info:
            _validate_agents_dir(bad_dir)
        assert exc_info.value.code == 1

    def test_accepts_valid_agents_dir(self, fake_home: Path) -> None:
        valid_dir = fake_home / ".kiro" / "agents"
        valid_dir.mkdir(parents=True)
        # Should not raise
        _validate_agents_dir(valid_dir)


# ── Tests: CLI argument handling ───────────────────────────────────────────


class TestCLIArguments:
    """argparse argument validation."""

    def test_rejects_unknown_agent_name(
        self,
        fake_home: Path,
        fake_agent_src: Path,
        deterministic_paths: None,
    ) -> None:
        with pytest.raises(SystemExit) as exc_info:
            main(["bogus"])
        # argparse uses exit code 2 for argument errors
        assert exc_info.value.code == 2

    def test_rejects_missing_argument(
        self,
        fake_home: Path,
        fake_agent_src: Path,
        deterministic_paths: None,
    ) -> None:
        with pytest.raises(SystemExit) as exc_info:
            main([])
        assert exc_info.value.code == 2

    def test_installs_arth(
        self,
        fake_home: Path,
        fake_agent_src: Path,
        deterministic_paths: None,
    ) -> None:
        assert main(["arth"]) == 0
        out_path = fake_home / ".kiro" / "agents" / "arth.json"
        assert out_path.exists()
        written = json.loads(out_path.read_text())
        assert written["name"] == "arth"

    def test_installs_arth_test(
        self,
        fake_home: Path,
        fake_agent_src: Path,
        deterministic_paths: None,
    ) -> None:
        assert main(["arth-test"]) == 0
        out_path = fake_home / ".kiro" / "agents" / "arth-test.json"
        assert out_path.exists()
        written = json.loads(out_path.read_text())
        assert written["name"] == "arth-test"

    def test_separate_invocations_install_separate_files(
        self,
        fake_home: Path,
        fake_agent_src: Path,
        deterministic_paths: None,
    ) -> None:
        assert main(["arth"]) == 0
        assert main(["arth-test"]) == 0

        agents = fake_home / ".kiro" / "agents"
        assert (agents / "arth.json").exists()
        assert (agents / "arth-test.json").exists()
