"""Guard test: no production code outside the LLM package may import LLM providers.

After the ACP cutover (Milestone D), every production LLM call flows through
Kiro CLI's ACP loop.  The ``finagent.llm`` subpackage is retained as dormant
code (R11 §3), but no production module may reference it.

This test performs a static AST scan over ``src/finagent/`` — excluding the
allowed packages (``finagent/llm/``, ``finagent/mcp_server/``) and the test
suite — and asserts that no module imports ``get_provider``,
``LLMProvider``, or any concrete provider subclass.

Validates: Requirement 11.1, 11.2, 11.3, 16.5
"""

import ast
import os
from pathlib import Path

import pytest

# Root of the finagent package
_SRC_ROOT = Path(__file__).resolve().parents[2]  # src/
_PACKAGE_ROOT = _SRC_ROOT / "finagent"

# Directories excluded from the scan
_EXCLUDED_DIRS = {
    _PACKAGE_ROOT / "llm",
    _PACKAGE_ROOT / "mcp_server",
    _SRC_ROOT / "tests",
}

# Symbols that must NOT appear as imports in production code
_FORBIDDEN_SYMBOLS = {
    "get_provider",
    "LLMProvider",
    "KiroCLIProvider",
    "GeminiCLIProvider",
    "GeminiAPIProvider",
}

# Module paths that are forbidden to import from
_FORBIDDEN_MODULES = {
    "finagent.llm",
    "finagent.llm.base",
    "finagent.llm.registry",
    "finagent.llm.kiro",
    "finagent.llm.gemini",
    "finagent.llm.gemini_api",
}


def _is_excluded(path: Path) -> bool:
    """Return True if *path* is inside any excluded directory."""
    for excl in _EXCLUDED_DIRS:
        try:
            path.relative_to(excl)
            return True
        except ValueError:
            continue
    return False


def _collect_python_files() -> list[Path]:
    """Collect all .py files under finagent/ that are not excluded."""
    results: list[Path] = []
    for root, dirs, files in os.walk(_PACKAGE_ROOT):
        root_path = Path(root)
        # Prune excluded directories and __pycache__
        dirs[:] = [
            d for d in dirs
            if not _is_excluded(root_path / d) and d != "__pycache__"
        ]
        for fname in files:
            if fname.endswith(".py"):
                fpath = root_path / fname
                if not _is_excluded(fpath):
                    results.append(fpath)
    return results


def _find_violations(filepath: Path) -> list[str]:
    """Parse *filepath* and return a list of violation descriptions."""
    try:
        source = filepath.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(filepath))
    except (SyntaxError, UnicodeDecodeError):
        return []  # Skip unparseable files

    violations: list[str] = []
    rel = filepath.relative_to(_SRC_ROOT)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                module_name = alias.name
                if module_name in _FORBIDDEN_MODULES:
                    violations.append(
                        f"{rel}:{node.lineno} — `import {module_name}`"
                    )

        elif isinstance(node, ast.ImportFrom):
            module_name = node.module or ""
            # Check if importing from a forbidden module
            if module_name in _FORBIDDEN_MODULES:
                imported_names = [a.name for a in node.names]
                violations.append(
                    f"{rel}:{node.lineno} — "
                    f"`from {module_name} import {', '.join(imported_names)}`"
                )
            # Also catch relative imports that resolve to llm symbols
            # e.g. `from .llm import get_provider` inside finagent/
            elif module_name.endswith(".llm") or module_name == "llm":
                imported_names = [a.name for a in node.names]
                forbidden_here = _FORBIDDEN_SYMBOLS & set(imported_names)
                if forbidden_here:
                    violations.append(
                        f"{rel}:{node.lineno} — "
                        f"`from {module_name} import {', '.join(sorted(forbidden_here))}`"
                    )

    return violations


def test_no_production_llm_imports():
    """No production module outside finagent/llm may import LLM providers.

    This enforces R11: all inference flows through Kiro CLI's ACP loop.
    The llm subpackage is retained as dormant code but must have zero
    production callers after the ACP cutover.
    """
    python_files = _collect_python_files()
    assert python_files, "Expected to find Python files to scan"

    all_violations: list[str] = []
    for fpath in python_files:
        all_violations.extend(_find_violations(fpath))

    if all_violations:
        msg = (
            "Production code imports LLM providers in violation of R11 "
            "(all inference must flow through ACP):\n\n"
            + "\n".join(f"  • {v}" for v in all_violations)
            + "\n\nRemove these imports or move the code into finagent/llm/."
        )
        pytest.fail(msg)
