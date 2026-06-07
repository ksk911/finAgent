"""Evaluation feedback persistence operations.

Stores human evaluations of agent responses for quality tracking.
Only active when DEV_MODE=1 (beta environment).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from finagent.storage.database import get_session
from finagent.storage.models import Evaluation


def save_evaluation(
    user_id: int,
    message_id: int | None,
    conversation_id: int | None,
    query: str,
    response: str,
    domain: str,
    evaluation: dict,
    fix_target: str | None = None,
    expected: str | None = None,
    evaluator: str | None = None,
) -> int:
    """Save a human evaluation of an agent response.

    Returns the evaluation's primary key.
    """
    with get_session() as db:
        ev = Evaluation(
            user_id=user_id,
            message_id=message_id,
            conversation_id=conversation_id,
            query=query,
            response=response,
            domain=domain,
            evaluation=evaluation,
            fix_target=fix_target or "",
            expected=expected or "",
            evaluator=evaluator or "",
        )
        db.add(ev)
        db.commit()
        db.refresh(ev)
        return ev.id


def load_evaluations(limit: int = 100) -> list[dict]:
    """Load recent evaluations, newest first."""
    with get_session() as db:
        stmt = (
            select(Evaluation)
            .order_by(Evaluation.created_at.desc())
            .limit(limit)
        )
        rows = db.execute(stmt).scalars().all()
        return [
            {
                "id": r.id,
                "user_id": r.user_id,
                "message_id": r.message_id,
                "conversation_id": r.conversation_id,
                "query": r.query,
                "response": r.response,
                "domain": r.domain,
                "evaluation": r.evaluation,
                "fix_target": r.fix_target,
                "expected": r.expected,
                "evaluator": r.evaluator,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]


def export_evaluations_to_json(output_dir: str | Path) -> Path:
    """Export all evaluations to a JSON file in the given directory.

    Returns the path to the written file.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    evals = load_evaluations(limit=10000)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    output_file = output_dir / f"evaluations_{timestamp}.json"
    output_file.write_text(json.dumps(evals, indent=2, ensure_ascii=False))
    return output_file
