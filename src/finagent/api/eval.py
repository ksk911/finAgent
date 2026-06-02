"""Evaluation feedback API — human evaluation of agent responses.

Only available when DEV_MODE=1 (beta environment).
Provides endpoints to submit and retrieve evaluations.
"""
import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from finagent.api.deps import _DEV_MODE, require_auth
from finagent.storage.eval_ops import save_evaluation, load_evaluations

log = logging.getLogger("finagent")
router = APIRouter(tags=["eval"])


class SegmentEval(BaseModel):
    verdict: str  # pass, fail, partial, na
    notes: str | None = None


class EvalRequest(BaseModel):
    message_id: int | None = None
    conversation_id: int | None = None
    query: str
    response: str
    domain: str = "general"
    evaluation: dict[str, dict]  # segment_name -> {verdict, notes}
    fix_target: str = ""
    expected: str = ""
    evaluator: str = ""


@router.post("/eval/feedback")
async def submit_feedback(request: Request, body: EvalRequest):
    """Submit a human evaluation of an agent response. DEV_MODE only."""
    if not _DEV_MODE:
        raise HTTPException(status_code=404)

    user_id = require_auth(request)

    eval_id = save_evaluation(
        user_id=user_id,
        message_id=body.message_id,
        conversation_id=body.conversation_id,
        query=body.query,
        response=body.response,
        domain=body.domain,
        evaluation=body.evaluation,
        fix_target=body.fix_target,
        expected=body.expected,
        evaluator=body.evaluator,
    )

    log.info(f"📝 Evaluation saved: id={eval_id}, domain={body.domain}, evaluator={body.evaluator}")
    return JSONResponse({"status": "ok", "eval_id": eval_id})


@router.get("/eval/feedback")
async def list_feedback(request: Request):
    """List recent evaluations. DEV_MODE only."""
    if not _DEV_MODE:
        raise HTTPException(status_code=404)

    require_auth(request)
    evals = load_evaluations(limit=100)
    return JSONResponse({"evaluations": evals})
