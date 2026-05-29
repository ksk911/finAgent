"""Conversations API — list, create, archive conversations per user.

Every route resolves user_id via the same require_auth/DEV_MODE cookie path
used by the rest of the API and rejects requests targeting another user's
conversation with 403.

Validates: Requirement 2.1, 2.2, 2.6, 2.7
"""
import logging

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from finagent.api.deps import require_auth
from finagent.storage.conversation_ops import (
    create_conversation,
    list_conversations,
    get_conversation,
    archive_conversation,
)

log = logging.getLogger("finagent")
router = APIRouter(prefix="/conversations", tags=["conversations"])


class CreateConversationRequest(BaseModel):
    title: str | None = None


# ---------------------------------------------------------------------------
# GET /conversations — list conversations for the authenticated user
# ---------------------------------------------------------------------------


@router.get("")
async def list_user_conversations(
    include_archived: bool = False,
    user_id: int = Depends(require_auth),
):
    """Return conversations owned by the authenticated user.

    Excludes archived conversations by default. Pass ?include_archived=true
    to include them.
    """
    conversations = list_conversations(user_id, include_archived=include_archived)
    return JSONResponse({
        "conversations": [
            {
                "id": c.id,
                "title": c.title,
                "created_at": c.created_at.isoformat() if c.created_at else None,
                "last_message_at": c.last_message_at.isoformat() if c.last_message_at else None,
                "archived_at": c.archived_at.isoformat() if c.archived_at else None,
                "acp_session_id": c.acp_session_id,
            }
            for c in conversations
        ]
    })


# ---------------------------------------------------------------------------
# POST /conversations — create a new conversation
# ---------------------------------------------------------------------------


@router.post("")
async def create_user_conversation(
    body: CreateConversationRequest | None = None,
    user_id: int = Depends(require_auth),
):
    """Create a new conversation for the authenticated user.

    The conversation starts with acp_session_id unset — it is populated on
    the first chat turn when Kiro_CLI returns a session id.
    """
    title = body.title if body else None
    conv = create_conversation(user_id, title=title)
    return JSONResponse(
        {
            "id": conv.id,
            "title": conv.title,
            "created_at": conv.created_at.isoformat() if conv.created_at else None,
            "last_message_at": None,
            "archived_at": None,
            "acp_session_id": None,
        },
        status_code=201,
    )


# ---------------------------------------------------------------------------
# POST /conversations/{id}/archive — soft-delete a conversation
# ---------------------------------------------------------------------------


@router.post("/{conversation_id}/archive")
async def archive_user_conversation(
    conversation_id: int,
    user_id: int = Depends(require_auth),
):
    """Archive (soft-delete) a conversation.

    Rejects with 404 if the conversation does not exist, or 403 if the
    authenticated user does not own it.
    """
    conv = get_conversation(conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")

    # Ownership check — reject before any mutation (R2.6)
    if conv.user_id != user_id:
        raise HTTPException(status_code=403, detail="Not your conversation")

    archive_conversation(conversation_id)
    return JSONResponse({"status": "archived"})
