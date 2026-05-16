"""Unit tests for scripts/install_arth_agent.py.

Covers:
- Writes a fresh arth.json when none exists
- Leaves an already-correct file untouched
- Rewrites a stale file (different path/secret) on re-run
- Refuses to write outside ~/.kiro/agents/

Validates: Requirement 13.1, 13.2
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pytest

# The installer lives in scripts/, not in the finagent package.
# Add it to sys.path so we can import its internals.
_scripts_dir = Path(__file__).resolve().parent.parent.parent.parent / "scripts"
sys.path.insert(0, str(_scripts_dir))

from install_arth_agent import (  # noqa: E402
    _build_agent_config,
    _configs_match,
    _validate_agents_dir,
    _write_config,
    _get_or_create_secret,
    main,
)


@pytest.fixture
def fake_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Set up a fake home directory with ~/.kiro/agents/ structure."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))
    return home


@pytest.fixture
def agents_dir(fake_home: Path) -> Path:
    """Create and return the fake ~/.kiro/agents/ directory."""
    d = fake_home / ".kiro" / "agents"
    d.mkdir(parents=True)
    return d


class TestWriteFreshConfig:
    """Writes a fresh arth.json when none exists."""

    def test_creates_arth_json_when_missing(
        self, agents_dir: Path
    ) -> None:
        config = _build_agent_config("/usr/bin/python3", "/data/finagent.db", "secret123")
        arth_path = agents_dir / "arth.json"

        assert not arth_path.exists()
        wrote = _write_config(arth_path, config)

        assert wrote is True
        assert arth_path.exists()
        written = json.loads(arth_path.read_text())
        assert written["name"] == "arth"
        assert written["mcpServers"]["arth-tools"]["command"] == "/usr/bin/python3"
        assert written["mcpServers"]["arth-tools"]["env"]["ARTH_DB_PATH"] == "/data/finagent.db"
        assert written["mcpServers"]["arth-tools"]["env"]["ARTH_MCP_SECRET"] == "secret123"

    def test_creates_parent_directories(self, fake_home: Path) -> None:
        # Don't pre-create agents_dir — let _write_config handle it
        config = _build_agent_config("/usr/bin/python3", "/data/finagent.db", "secret123")
        arth_path = fake_home / ".kiro" / "agents" / "arth.json"

        wrote = _write_config(arth_path, config)

        assert wrote is True
        assert arth_path.exists()

    def test_main_creates_both_configs(
        self, fake_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PYTHON_BIN", "/usr/bin/python3")
        # Patch _resolve_db_path and _resolve_test_db_path to avoid filesystem deps
        monkeypatch.setattr(
            "install_arth_agent._resolve_db_path",
            lambda: "/data/finagent.db",
        )
        monkeypatch.setattr(
            "install_arth_agent._resolve_test_db_path",
            lambda: "/tmp/arth-test/finagent-test.db",
        )

        result = main()

        assert result == 0
        agents_dir = fake_home / ".kiro" / "agents"
        assert (agents_dir / "arth.json").exists()
        assert (agents_dir / "arth-test.json").exists()

        arth = json.loads((agents_dir / "arth.json").read_text())
        assert arth["name"] == "arth"
        assert arth["model"] == "claude-sonnet-4.6"

        test = json.loads((agents_dir / "arth-test.json").read_text())
        assert test["name"] == "arth-test"
        assert test["mcpServers"]["arth-tools"]["env"]["ARTH_DB_PATH"] == "/tmp/arth-test/finagent-test.db"


class TestIdempotentNoChange:
    """Leaves an already-correct file untouched."""

    def test_does_not_rewrite_matching_config(self, agents_dir: Path) -> None:
        config = _build_agent_config("/usr/bin/python3", "/data/finagent.db", "secret123")
        arth_path = agents_dir / "arth.json"

        # Write it once
        _write_config(arth_path, config)
        mtime_before = arth_path.stat().st_mtime

        # Small delay to ensure mtime would differ if rewritten
        time.sleep(0.01)

        # Write again — should be a no-op
        wrote = _write_config(arth_path, config)

        assert wrote is False
        mtime_after = arth_path.stat().st_mtime
        assert mtime_before == mtime_after

    def test_configs_match_ignores_key_order(self) -> None:
        a = {"name": "arth", "model": "claude-sonnet-4.6", "tools": ["@arth-tools"]}
        b = {"tools": ["@arth-tools"], "name": "arth", "model": "claude-sonnet-4.6"}
        assert _configs_match(a, b) is True

    def test_configs_match_detects_difference(self) -> None:
        a = {"name": "arth", "model": "claude-sonnet-4.6"}
        b = {"name": "arth", "model": "claude-opus-4"}
        assert _configs_match(a, b) is False

    def test_main_exits_zero_when_already_correct(
        self, fake_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        monkeypatch.setenv("PYTHON_BIN", "/usr/bin/python3")
        monkeypatch.setattr(
            "install_arth_agent._resolve_db_path",
            lambda: "/data/finagent.db",
        )
        monkeypatch.setattr(
            "install_arth_agent._resolve_test_db_path",
            lambda: "/tmp/arth-test/finagent-test.db",
        )

        # First run — installs
        result1 = main()
        assert result1 == 0

        # Second run — no changes
        result2 = main()
        assert result2 == 0

        captured = capsys.readouterr()
        assert "already up to date" in captured.out


class TestRewriteStaleConfig:
    """Rewrites a stale file (different path/secret) on re-run."""

    def test_overwrites_when_python_path_differs(self, agents_dir: Path) -> None:
        old_config = _build_agent_config("/old/python", "/data/finagent.db", "secret123")
        new_config = _build_agent_config("/new/python", "/data/finagent.db", "secret123")
        arth_path = agents_dir / "arth.json"

        _write_config(arth_path, old_config)
        wrote = _write_config(arth_path, new_config)

        assert wrote is True
        written = json.loads(arth_path.read_text())
        assert written["mcpServers"]["arth-tools"]["command"] == "/new/python"

    def test_overwrites_when_secret_differs(self, agents_dir: Path) -> None:
        old_config = _build_agent_config("/usr/bin/python3", "/data/finagent.db", "old-secret")
        new_config = _build_agent_config("/usr/bin/python3", "/data/finagent.db", "new-secret")
        arth_path = agents_dir / "arth.json"

        _write_config(arth_path, old_config)
        wrote = _write_config(arth_path, new_config)

        assert wrote is True
        written = json.loads(arth_path.read_text())
        assert written["mcpServers"]["arth-tools"]["env"]["ARTH_MCP_SECRET"] == "new-secret"

    def test_overwrites_when_db_path_differs(self, agents_dir: Path) -> None:
        old_config = _build_agent_config("/usr/bin/python3", "/old/path.db", "secret123")
        new_config = _build_agent_config("/usr/bin/python3", "/new/path.db", "secret123")
        arth_path = agents_dir / "arth.json"

        _write_config(arth_path, old_config)
        wrote = _write_config(arth_path, new_config)

        assert wrote is True
        written = json.loads(arth_path.read_text())
        assert written["mcpServers"]["arth-tools"]["env"]["ARTH_DB_PATH"] == "/new/path.db"

    def test_overwrites_corrupt_json(self, agents_dir: Path) -> None:
        arth_path = agents_dir / "arth.json"
        arth_path.write_text("this is not valid json {{{")

        config = _build_agent_config("/usr/bin/python3", "/data/finagent.db", "secret123")
        wrote = _write_config(arth_path, config)

        assert wrote is True
        written = json.loads(arth_path.read_text())
        assert written["name"] == "arth"


class TestRefuseWriteOutsideAgentsDir:
    """Refuses to write outside ~/.kiro/agents/."""

    def test_rejects_path_outside_kiro_agents(
        self, fake_home: Path
    ) -> None:
        # Try to validate a directory that's not under ~/.kiro/agents/
        bad_dir = fake_home / "somewhere" / "else"
        bad_dir.mkdir(parents=True)

        with pytest.raises(SystemExit) as exc_info:
            _validate_agents_dir(bad_dir)
        assert exc_info.value.code == 1

    def test_rejects_traversal_attack(self, fake_home: Path) -> None:
        # Path that looks like it's under .kiro but traverses out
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


class TestGetOrCreateSecret:
    """Test secret persistence across runs."""

    def test_creates_new_secret_when_none_exists(self, agents_dir: Path) -> None:
        secret = _get_or_create_secret(agents_dir)
        assert len(secret) >= 32
        assert (agents_dir / ".arth-mcp-secret").exists()

    def test_reuses_existing_secret(self, agents_dir: Path) -> None:
        secret1 = _get_or_create_secret(agents_dir)
        secret2 = _get_or_create_secret(agents_dir)
        assert secret1 == secret2

    def test_regenerates_if_secret_too_short(self, agents_dir: Path) -> None:
        secret_file = agents_dir / ".arth-mcp-secret"
        secret_file.write_text("short\n")

        secret = _get_or_create_secret(agents_dir)
        assert len(secret) >= 32
        assert secret != "short"
