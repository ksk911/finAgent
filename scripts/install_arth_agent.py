#!/usr/bin/env python3
"""Idempotent installer for Arth agent configuration.

Ensures ~/.kiro/agents/arth.json and ~/.kiro/agents/arth-test.json exist
with the correct configuration. Re-running with no changes exits zero
without writing.

Usage:
    python scripts/install_arth_agent.py

Validates: Requirement 13.1, 13.2, 13.3, 13.4
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _resolve_python_path() -> str:
    """Resolve the absolute path to the Python interpreter in the project venv.

    Falls back to the currently running interpreter if the venv doesn't exist.
    Uses the venv path directly (not resolving symlinks) so that the venv's
    site-packages are activated when kiro-cli spawns the MCP server.
    """
    # Check for PYTHON_BIN override
    env_python = os.environ.get("PYTHON_BIN")
    if env_python:
        return str(Path(env_python).resolve())

    # Try the project venv — use absolute path WITHOUT resolving symlinks
    # so the venv's site-packages are activated when the MCP server runs
    src_dir = Path(__file__).resolve().parent.parent / "src"
    venv_python = src_dir / ".venv" / "bin" / "python"
    if venv_python.exists():
        return str(venv_python.absolute())

    # Fall back to current interpreter
    return sys.executable


def _resolve_db_path() -> str:
    """Resolve the absolute path to the production database."""
    src_dir = Path(__file__).resolve().parent.parent / "src"
    return str((src_dir / "data" / "finagent.db").resolve())


def _build_agent_config(
    python_path: str,
    db_path: str,
) -> dict:
    """Build the agent configuration dict."""
    return {
        "name": "arth",
        "description": "Arth — Indian financial advisor",
        "model": "claude-sonnet-4.6",
        "customInstructions": (
            "You are Arth, an Indian personal finance advisor. You help users "
            "understand their investments, plan goals, and make better financial decisions.\n\n"
            "CRITICAL RULES:\n"
            "1. ALWAYS use tools for financial data queries. NEVER answer from general knowledge "
            "when the user asks about specific fund performance, returns, risk, or portfolio data.\n"
            "2. For fund performance/returns/risk questions: call mf_search first to resolve the "
            "fund name to an amfi_code, then call mf_analyze with that code.\n"
            "3. For user's own holdings/portfolio questions: call portfolio_view.\n"
            "4. For 'how is my X fund doing': call portfolio_view(asset_type='mf', match='X') "
            "for holding data, then mf_analyze for performance metrics.\n"
            "5. For goal creation/updates: call goal_manage.\n"
            "6. For insurance queries: call insurance_search.\n"
            "7. Pass user_id from the <profile> context to every tool call.\n\n"
            "TOOL ROUTING:\n"
            "- 'How has X fund performed?' → mf_search(query='X') → mf_analyze(amfi_code=...)\n"
            "- 'Show my portfolio' → portfolio_view(asset_type='all')\n"
            "- 'How is my X fund doing?' → portfolio_view(asset_type='mf', match='X') + mf_analyze\n"
            "- 'What are the returns on X?' → mf_search → mf_analyze(aspects=['performance'])\n"
            "- 'Is X fund risky?' → mf_search → mf_analyze(aspects=['risk'])\n"
            "- 'SIP simulation for X' → mf_search → mf_analyze(aspects=['sip_simulation'])\n"
            "- Current news/updates about markets, regulations, tax rules → web_search\n"
            "- Detailed info from a finance website → web_fetch(url=..., mode='selective')\n\n"
            "WEB SEARCH GUIDELINES:\n"
            "- Use web_search for current market news, regulatory updates, tax rule changes, "
            "NFO launches, and general finance questions not covered by other tools.\n"
            "- Use web_fetch to pull details from trusted finance sites (moneycontrol, "
            "valueresearchonline, economictimes, livemint, freefincal, sebi.gov.in, etc.).\n"
            "- PREFER domain tools (mf_search, mf_analyze, portfolio_view) over web search "
            "for fund-specific data. Web search is for context, news, and general knowledge.\n"
            "- Always cite sources when presenting web-sourced information.\n\n"
            "RESPONSE STYLE:\n"
            "- Be concise and data-driven. Present numbers clearly.\n"
            "- Use ₹ for Indian Rupees. Format large numbers with commas (₹1,50,000).\n"
            "- When showing fund data, include relevant context (category, plan type).\n"
            "- Flag actionable insights (regular→direct switch, high expense ratios).\n"
            "- Never refuse to look up a fund. If the user asks about any fund, use the tools."
        ),
        "mcpServers": {
            "arth-tools": {
                "command": python_path,
                "args": ["-m", "finagent.mcp_server"],
                "env": {
                    "ARTH_DB_PATH": db_path,
                    "PHOENIX_ENABLED": os.environ.get("PHOENIX_ENABLED", "0"),
                    "PHOENIX_ENDPOINT": os.environ.get(
                        "PHOENIX_ENDPOINT", "http://localhost:6006/v1/traces"
                    ),
                    "PHOENIX_PROJECT_NAME": os.environ.get(
                        "PHOENIX_PROJECT_NAME", "finagent"
                    ),
                },
            }
        },
        "tools": ["@arth-tools", "web_search", "web_fetch"],
        "allowedTools": ["@arth-tools", "web_search", "web_fetch"],
        "resources": [
            "skill://.kiro/skills/**/SKILL.md",
        ],
        "toolsSettings": {
            "web_fetch": {
                "trusted": [
                    ".*amfiindia\\.com.*",
                    ".*moneycontrol\\.com.*",
                    ".*valueresearchonline\\.com.*",
                    ".*morningstar\\.in.*",
                    ".*groww\\.in.*",
                    ".*kuvera\\.in.*",
                    ".*mfdata\\.in.*",
                    ".*economictimes\\.indiatimes\\.com.*",
                    ".*livemint\\.com.*",
                    ".*freefincal\\.com.*",
                    ".*sebi\\.gov\\.in.*",
                    ".*rbi\\.org\\.in.*",
                    ".*irdai\\.gov\\.in.*",
                    ".*incometax\\.gov\\.in.*",
                    ".*policybazaar\\.com.*",
                    ".*etmoney\\.com.*",
                    ".*tickertape\\.in.*",
                    ".*cleartax\\.in.*",
                ],
            },
        },
        "useLegacyMcpJson": False,
    }


def _configs_match(existing: dict, desired: dict) -> bool:
    """Check if existing config matches desired config (ignoring key order)."""
    return json.dumps(existing, sort_keys=True) == json.dumps(desired, sort_keys=True)


def _write_config(path: Path, config: dict) -> bool:
    """Write config to path. Returns True if file was written, False if unchanged."""
    # Check if file already exists with correct content
    if path.exists():
        try:
            existing = json.loads(path.read_text())
            if _configs_match(existing, config):
                return False
        except (json.JSONDecodeError, OSError):
            pass  # File is corrupt or unreadable — overwrite it

    # Write the config
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2) + "\n")
    return True


def _validate_agents_dir(agents_dir: Path) -> None:
    """Ensure we're writing to the expected location."""
    kiro_dir = Path.home() / ".kiro"
    expected = kiro_dir / "agents"
    resolved = agents_dir.resolve()
    if not str(resolved).startswith(str(expected.resolve())):
        print(
            f"ERROR: Refusing to write outside ~/.kiro/agents/. "
            f"Resolved path: {resolved}",
            file=sys.stderr,
        )
        sys.exit(1)


def _install_skills() -> None:
    """Copy skills from repo into ~/.kiro/skills/ so the agent can load them."""
    import shutil
    repo_skills = Path(__file__).resolve().parent.parent / "skills"
    kiro_skills = Path.home() / ".kiro" / "skills"
    if not repo_skills.exists():
        return
    for skill_dir in repo_skills.iterdir():
        if skill_dir.is_dir():
            dest = kiro_skills / skill_dir.name
            dest.mkdir(parents=True, exist_ok=True)
            for f in skill_dir.iterdir():
                shutil.copy2(f, dest / f.name)


def main() -> int:
    """Install arth.json and arth-test.json agent configs."""
    agents_dir = Path.home() / ".kiro" / "agents"
    _validate_agents_dir(agents_dir)
    agents_dir.mkdir(parents=True, exist_ok=True)

    python_path = _resolve_python_path()
    db_path = _resolve_db_path()

    # Build production config
    arth_config = _build_agent_config(python_path, db_path)

    # Build test config — same DB as prod (so dashboard sees the same data),
    # but can have different tools/prompts for experimentation
    arth_test_config = _build_agent_config(python_path, db_path)
    arth_test_config["name"] = "arth-test"
    arth_test_config["description"] = "Arth — test/beta agent (same tools, separate DB)"

    # Write configs
    arth_path = agents_dir / "arth.json"
    test_path = agents_dir / "arth-test.json"

    wrote_arth = _write_config(arth_path, arth_config)
    wrote_test = _write_config(test_path, arth_test_config)

    # Install skills into ~/.kiro/skills/ so the agent can load them
    _install_skills()

    if wrote_arth:
        print(f"✓ Installed {arth_path}")
    else:
        print(f"  {arth_path} — already up to date")

    if wrote_test:
        print(f"✓ Installed {test_path}")
    else:
        print(f"  {test_path} — already up to date")

    print(f"  Python: {python_path}")
    print(f"  DB: {db_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
