#!/usr/bin/env python3
"""Idempotent installer for Arth agent configuration.

Reads agent definitions from ``agent/<name>/`` (peer of ``src/`` and
``scripts/``), substitutes install-time values into the template, and writes
the result to ``~/.kiro/agents/<name>.json``. Re-running with no changes
exits zero without writing.

Usage:
    python scripts/install_arth_agent.py <agent-name>

Where ``<agent-name>`` is one of: ``arth``, ``arth-test``, ``arth-tax``.

Source layout::

    agent/<name>/
    ├── agent.json       # template with sentinel values
    ├── soul.md          # full prose, embedded as the prompt string
    ├── steering/        # always-included markdown context (file:// resources)
    └── skills/          # SKILL.md folders (skill:// resources, loaded on match)

Install-time substitutions:

    __FROM_FILE__       → contents of soul.md
    __PYTHON_PATH__     → absolute path to the Python interpreter
    __DB_PATH__         → absolute path to the local SQLite DB
    __AGENT_DIR__       → absolute path to agent/<name>/
    __SKILLS_DIR__      → path to skills/ (fetched from GitHub if GITHUB_PAT set)

Validates: Requirement 13.1, 13.2, 13.3, 13.4
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

VALID_AGENT_NAMES = ("arth", "arth-test", "arth-tax", "arth-tax-v2")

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


def _resolve_skills_dir(agent_dir: Path) -> Path:
    """Resolve the absolute path to the skills directory.

    Resolution order:
    1. ``SKILLS_DIR`` env var — explicit override for any environment.
    2. ``GITHUB_PAT`` / ``GH_TOKEN`` — fetch from arth-knowledge-repo (prod/beta).
    3. Local checkout at ``../arth-knowledge-repo/skills`` (sibling of this repo).
    4. Fallback to ``agent/<name>/skills/`` (limited, bundled skills).

    The remote fetch overwrites the local cache on every install,
    keeping prod in sync with the knowledge repo. v2.
    """
    # 1. Explicit override
    env_skills = os.environ.get("SKILLS_DIR")
    if env_skills:
        p = Path(env_skills)
        if p.exists():
            print(f"✓ Using SKILLS_DIR override: {p}", file=sys.stderr)
            return p
        print(f"WARNING: SKILLS_DIR={env_skills} does not exist, trying other sources", file=sys.stderr)

    # 2. Remote fetch via GitHub token
    token = os.environ.get("GITHUB_PAT") or os.environ.get("GH_TOKEN")

    if token:
        target_dir = _REPO_ROOT / ".kiro" / "skills"
        repo_url = f"https://{token}@github.com/suraj1074/arth-knowledge-repo.git"

        # Retry git clone up to 3 times (handles transient network/GitHub errors)
        for attempt in range(3):
            try:
                # Wait before clone to avoid timing issues
                time.sleep(2 if attempt == 0 else 5)

                with tempfile.TemporaryDirectory() as tmp:
                    result = subprocess.run(
                        ["git", "clone", "--depth", "1", "--filter=blob:none",
                         repo_url, tmp],
                        capture_output=True,
                        timeout=30,
                    )

                    if result.returncode != 0:
                        stderr = result.stderr.decode('utf-8', errors='ignore')
                        raise subprocess.CalledProcessError(
                            result.returncode, result.args, result.stdout, result.stderr
                        )

                    src = Path(tmp) / "skills"
                    if src.exists():
                        # Wipe and overwrite — knowledge repo is the source of truth
                        if target_dir.exists():
                            subprocess.run(["rm", "-rf", str(target_dir)], check=True)
                        target_dir.parent.mkdir(parents=True, exist_ok=True)
                        subprocess.run(["cp", "-r", str(src), str(target_dir)], check=True)
                        print(f"✓ Fetched skills from knowledge repo (attempt {attempt + 1})", file=sys.stderr)
                        return target_dir
                    else:
                        print(
                            f"WARNING: skills/ not found in cloned repo (attempt {attempt + 1})",
                            file=sys.stderr,
                        )
                        break

            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
                if attempt < 2:
                    print(f"Git clone attempt {attempt + 1}/3 failed, retrying...", file=sys.stderr)
                    continue

                # All attempts failed
                stderr = getattr(e, 'stderr', b'')
                if stderr:
                    stderr_text = stderr.decode('utf-8', errors='ignore')[:200]
                    print(f"ERROR: Git clone failed after 3 attempts: {stderr_text}", file=sys.stderr)
                else:
                    print(f"ERROR: Git clone failed after 3 attempts: {e}", file=sys.stderr)

                # Fallback to cached skills if they exist
                if target_dir.exists():
                    print(f"Using cached skills at {target_dir}", file=sys.stderr)
                    return target_dir

                print("WARNING: No cached skills available, falling back to local skills", file=sys.stderr)
                break

    # Fallback: local knowledge repo checkout (sibling directory)
    # Supports both relative to repo root and common dev layouts
    local_knowledge_paths = [
        _REPO_ROOT.parent / "arth-knowledge-repo" / "skills",  # sibling: ../arth-knowledge-repo/skills
        Path.home() / "Desktop" / "external" / "arth-knowledge-repo" / "skills",
    ]
    for local_path in local_knowledge_paths:
        if local_path.exists() and any(local_path.iterdir()):
            print(f"✓ Using local knowledge repo skills: {local_path}", file=sys.stderr)
            return local_path

    # Final fallback: bundled skills in agent directory
    return agent_dir / "skills"



def _resolve_database_url() -> str | None:
    """Resolve DATABASE_URL from the environment at install time.

    If set (e.g. on prod/beta pointing to Postgres), it gets baked into the
    agent config so the MCP server subprocess can reach the same database.
    Returns None if not set (local SQLite fallback applies).
    """
    return os.environ.get("DATABASE_URL") or None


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
    """Read agent/<name>/soul.md and return its text.

    A trailing newline (if any) is stripped so the embedded string matches
    the form that was previously inlined in Python.
    """
    instr_path = _AGENT_SRC_ROOT / agent_name / "soul.md"
    if not instr_path.exists():
        print(
            f"ERROR: soul.md not found: {instr_path}",
            file=sys.stderr,
        )
        sys.exit(1)
    text = instr_path.read_text()
    if text.endswith("\n"):
        text = text[:-1]
    return text


def _substitute(template: dict[str, Any], substitutions: dict[str, str]) -> dict[str, Any]:
    """Recursively replace sentinel strings in the template.

    Walks the nested dict/list structure. For every string value, applies
    ``str.replace`` for each sentinel → value pair. This handles both
    "string is exactly the sentinel" and "sentinel is embedded in a longer
    string" (e.g. ``"file://__AGENT_DIR__/steering/**/*.md"``).

    Sentinels are deliberately written as bare uppercase tokens with double
    underscores (e.g. ``__AGENT_DIR__``) so they're unlikely to appear in
    legitimate content.
    """
    def _walk(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: _walk(v) for k, v in node.items()}
        if isinstance(node, list):
            return [_walk(v) for v in node]
        if isinstance(node, str):
            for sentinel, replacement in substitutions.items():
                if sentinel in node:
                    node = node.replace(sentinel, replacement)
            return node
        return node

    return _walk(template)


def _build_agent_config(agent_name: str) -> dict[str, Any]:
    """Materialize the agent config for ``agent_name``.

    Reads the template and soul.md from ``agent/<name>/``, applies install-time
    substitutions, and returns the final config dict ready to write.
    """
    template = _load_template(agent_name)
    instructions = _load_custom_instructions(agent_name)
    agent_dir = (_AGENT_SRC_ROOT / agent_name).resolve()

    substitutions = {
        "__FROM_FILE__": instructions,
        "__PYTHON_PATH__": _resolve_python_path(),
        "__DB_PATH__": _resolve_db_path(),
        "__AGENT_DIR__": str(agent_dir),
        "__SKILLS_DIR__": str(_resolve_skills_dir(agent_dir)),
    }
    config = _substitute(template, substitutions)

    # Inject DATABASE_URL into MCP server env if set (prod/beta → Postgres).
    # kiro-cli does NOT inherit parent env for MCP subprocesses, so we must
    # bake it into the agent config at install time.
    database_url = _resolve_database_url()
    if database_url:
        mcp_env = config.get("mcpServers", {}).get("arth-tools", {}).get("env", {})
        mcp_env["DATABASE_URL"] = database_url
        config["mcpServers"]["arth-tools"]["env"] = mcp_env

    return config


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

    # Print each configured MCP server (name-agnostic — arth uses "arth-tools",
    # arth-tax uses "arth-tax-tools", etc.).
    for server_name, ms in config.get("mcpServers", {}).items():
        print(f"  MCP server '{server_name}':")
        if "command" in ms:
            print(f"    Python: {ms['command']}")
        if "url" in ms:
            print(f"    MCP URL: {ms['url']}")
        if "env" in ms and "ARTH_DB_PATH" in ms["env"]:
            print(f"    DB: {ms['env']['ARTH_DB_PATH']}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
