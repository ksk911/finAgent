#!/usr/bin/env python3
"""Export human evaluations from the database to a readable markdown report.

Usage:
    python scripts/export_evals.py                    # markdown to stdout
    python scripts/export_evals.py --json             # JSON to stdout
    python scripts/export_evals.py --out report.md    # write to file
    python scripts/export_evals.py --domain nps       # filter by domain
    python scripts/export_evals.py --fails-only       # only show failed segments
"""
import argparse
import json
import sys
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from finagent.storage.database import init_db
from finagent.storage.eval_ops import load_evaluations


VERDICT_ICON = {
    "pass": "✅",
    "fail": "❌",
    "partial": "⚠️",
    "na": "—",
}


def format_markdown(evals: list[dict], fails_only: bool = False) -> str:
    """Render evaluations as a readable markdown report."""
    if not evals:
        return "No evaluations found.\n"

    lines = []
    lines.append(f"# Human Evaluations ({len(evals)} total)\n")

    # Summary stats
    total_segments = 0
    fail_count = 0
    partial_count = 0
    for ev in evals:
        for seg, data in ev.get("evaluation", {}).items():
            total_segments += 1
            if data.get("verdict") == "fail":
                fail_count += 1
            elif data.get("verdict") == "partial":
                partial_count += 1

    lines.append(f"**Pass rate:** {total_segments - fail_count - partial_count}/{total_segments} segments")
    lines.append(f"**Failures:** {fail_count} | **Partial:** {partial_count}\n")
    lines.append("---\n")

    for i, ev in enumerate(evals, 1):
        evaluation = ev.get("evaluation", {})

        # In fails-only mode, skip if all segments pass
        if fails_only:
            has_issue = any(
                d.get("verdict") in ("fail", "partial")
                for d in evaluation.values()
            )
            if not has_issue:
                continue

        lines.append(f"## #{i} — [{ev['domain']}] {ev['query'][:80]}")
        lines.append(f"*Evaluated: {ev.get('created_at', '?')} by {ev.get('evaluator') or 'anonymous'}*\n")

        # Segment verdicts
        lines.append("| Segment | Verdict | Notes |")
        lines.append("|---------|---------|-------|")
        for seg, data in evaluation.items():
            verdict = data.get("verdict", "?")
            if fails_only and verdict == "pass":
                continue
            icon = VERDICT_ICON.get(verdict, verdict)
            notes = data.get("notes") or ""
            label = seg.replace("_", " ").title()
            lines.append(f"| {label} | {icon} {verdict} | {notes} |")

        lines.append("")

        # Fix target
        if ev.get("fix_target"):
            lines.append(f"**Fix target:** {ev['fix_target']}")

        # Expected
        if ev.get("expected"):
            lines.append(f"**Expected:** {ev['expected'][:200]}")

        # Response preview (truncated)
        response_preview = ev.get("response", "")[:300]
        if response_preview:
            lines.append(f"\n<details><summary>Response preview</summary>\n\n{response_preview}{'...' if len(ev.get('response', '')) > 300 else ''}\n\n</details>")

        lines.append("\n---\n")

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Export human evaluations")
    parser.add_argument("--json", action="store_true", help="Output as JSON instead of markdown")
    parser.add_argument("--out", type=str, help="Write to file instead of stdout")
    parser.add_argument("--domain", type=str, help="Filter by domain (nps, mf, goals, etc.)")
    parser.add_argument("--fails-only", action="store_true", help="Only show evaluations with failures")
    parser.add_argument("--limit", type=int, default=100, help="Max evaluations to export")
    args = parser.parse_args()

    init_db()

    # Ensure the evaluations table exists (may not be in alembic migrations yet)
    from finagent.storage.database import get_engine
    from finagent.storage.models import Evaluation
    Evaluation.__table__.create(get_engine(), checkfirst=True)

    evals = load_evaluations(limit=args.limit)

    # Filter by domain if specified
    if args.domain:
        evals = [e for e in evals if e["domain"] == args.domain]

    # Output
    if args.json:
        output = json.dumps(evals, indent=2, ensure_ascii=False)
    else:
        output = format_markdown(evals, fails_only=args.fails_only)

    if args.out:
        Path(args.out).write_text(output)
        print(f"Written to {args.out} ({len(evals)} evaluations)")
    else:
        print(output)


if __name__ == "__main__":
    main()
