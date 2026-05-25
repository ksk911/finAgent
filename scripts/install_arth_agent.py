#!/usr/bin/env python3
"""Idempotent installer for Arth agent configuration.

Reads agent definitions from ``agent/<name>/`` (peer of ``src/`` and
``scripts/``), substitutes install-time values into the template, and writes
the result to ``~/.kiro/agents/<name>.json``. Re-running with no changes
exits zero without writing.

Usage:
    python scripts/install_arth_agent.py <agent-name>

Where ``<agent-name>`` is one of: ``arth``, ``arth-test``.

Source layout::

    agent/<name>/
    ├── agent.json              # template with sentinel values
    ├── customInstructions.md   # full prose, embedded as a string
    └── skills/                 # SKILL.md folders (resources glob — added later)

Install-time substitutions:

    __FROM_FILE__       → contents of customInstructions.md
    __PYTHON_PATH__     → absolute path to the Python interpreter
    __DB_PATH__         → absolute path to the local SQLite DB

Validates: Requirement 13.1, 13.2, 13.3, 13.4
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

VALID_AGENT_NAMES = ("arth", "arth-test")

_REPO_ROOT = Path(__file__).resolve().parent.parent
_AGENT_SRC_ROOT = _REPO_ROOT / "agent"
_HOME_AGENTS_DIR = Path.home() / ".kiro" / "agents"


# ── Path resolution ────────────────────────────────────────────────────────


def _resolve_python_path() -> str:
    """Resolve the absolute path to the Python interpreter.

    Priority:
        1. ``PYTHON_BIN`` env var (resolved to absolute path).
        2. Project venv at ``src/.venv/bin/python`` (absolute, symlinks intact
           so the venv's site-packages are activated).
        3. Currently running interpreter.
    """
    env_python = os.environ.get("PYTHON_BIN")
    if env_python:
        return str(Path(env_python).resolve())

    venv_python = _REPO_ROOT / "src" / ".venv" / "bin" / "python"
    if venv_python.exists():
        return str(venv_python.absolute())

    return sys.executable


def _resolve_db_path() -> str:
    """Resolve the absolute path to the local SQLite DB.

    This value is baked into the agent config as ``ARTH_DB_PATH``. At runtime
    it acts as a fallback only — if ``DATABASE_URL`` is set in the MCP
    server's environment (e.g. Postgres on prod), that wins.
    """
    return str((_REPO_ROOT / "src" / "data" / "finagent.db").resolve())


# ── Source loading & substitution ──────────────────────────────────────────


def _load_template(agent_name: str) -> dict[str, Any]:
    """Read agent/<name>/agent.json as a dict."""
    template_path = _AGENT_SRC_ROOT / agent_name / "agent.json"
    if not template_path.exists():
        print(
            f"ERROR: Template not found: {template_path}",
            file=sys.stderr,
        )
        sys.exit(1)
    return json.loads(template_path.read_text())


def _load_custom_instructions(agent_name: str) -> str:
    """Read agent/<name>/customInstructions.md and return its text.

    A trailing newline (if any) is stripped so the embedded string matches
    the form that was previously inlined in Python.
    """
    instr_path = _AGENT_SRC_ROOT / agent_name / "customInstructions.md"
    if not instr_path.exists():
        print(
            f"ERROR: customInstructions.md not found: {instr_path}",
            file=sys.stderr,
        )
        sys.exit(1)
    text = instr_path.read_text()
    if text.endswith("\n"):
        text = text[:-1]
    return text


def _substitute(template: dict[str, Any], substitutions: dict[str, str]) -> dict[str, Any]:
    """Recursively replace sentinel strings in the template.

    Walks the nested dict/list structure and swaps any string value that
    matches a key in ``substitutions`` with the corresponding value.
    Substitutions are applied as exact-match string equality, not text
    interpolation — sentinels stand alone in their JSON slot.
    """
    def _walk(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: _walk(v) for k, v in node.items()}
        if isinstance(node, list):
            return [_walk(v) for v in node]
        if isinstance(node, str) and node in substitutions:
            return substitutions[node]
        return node

    return _walk(template)


def _build_agent_config(agent_name: str) -> dict[str, Any]:
    """Materialize the agent config for ``agent_name``.

    Reads the template and customInstructions from ``agent/<name>/``, applies
    install-time substitutions, and returns the final config dict ready to
    write.
    """
    template = _load_template(agent_name)
    instructions = _load_custom_instructions(agent_name)

    substitutions = {
        "__FROM_FILE__": instructions,
        "__PYTHON_PATH__": _resolve_python_path(),
        "__DB_PATH__": _resolve_db_path(),
    }
    return _substitute(template, substitutions)


# ── Idempotent write ───────────────────────────────────────────────────────


def _configs_match(existing: dict, desired: dict) -> bool:
    """Check if existing config matches desired config (ignoring key order)."""
    return json.dumps(existing, sort_keys=True) == json.dumps(desired, sort_keys=True)


def _write_config(path: Path, config: dict) -> bool:
    """Write config to path. Returns True if written, False if unchanged."""
    if path.exists():
        try:
            existing = json.loads(path.read_text())
            if _configs_match(existing, config):
                return False
        except (json.JSONDecodeError, OSError):
            pass  # File is corrupt or unreadable — overwrite it.

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2) + "\n")
    return True


def _validate_agents_dir(agents_dir: Path) -> None:
    """Ensure we're writing to ~/.kiro/agents/."""
    expected = (Path.home() / ".kiro" / "agents").resolve()
    resolved = agents_dir.resolve()
    if not str(resolved).startswith(str(expected)):
        print(
            f"ERROR: Refusing to write outside ~/.kiro/agents/. "
            f"Resolved path: {resolved}",
            file=sys.stderr,
        )
        sys.exit(1)


# ── Entry point ────────────────────────────────────────────────────────────


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Install an Arth agent config.")
    parser.add_argument(
        "agent_name",
        choices=VALID_AGENT_NAMES,
        help="Which agent to install (arth = production, arth-test = beta).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Install ``~/.kiro/agents/<agent_name>.json`` from agent/<agent_name>/."""
    args = _parse_args(argv)
    agent_name = args.agent_name

    _validate_agents_dir(_HOME_AGENTS_DIR)
    _HOME_AGENTS_DIR.mkdir(parents=True, exist_ok=True)

    config = _build_agent_config(agent_name)
    out_path = _HOME_AGENTS_DIR / f"{agent_name}.json"
    wrote = _write_config(out_path, config)

    if wrote:
        print(f"✓ Installed {out_path}")
    else:
        print(f"  {out_path} — already up to date")

    print(f"  Python: {config['mcpServers']['arth-tools']['command']}")
    print(f"  DB: {config['mcpServers']['arth-tools']['env']['ARTH_DB_PATH']}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
