"""ConversationRouter — maps conversation_id to ACP session lifecycle.

Handles get-or-create session, session-loss recovery, and ownership checks.

Validates: Requirement 2.3, 2.4, 2.5, 2.6, 9.1, 9.2, 9.3, 9.5
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from finagent.kiro.acp_manager import ACPManager, ACPSessionLostError
from finagent.storage.conversation_ops import get_conversation, set_acp_session_id, set_context_hash
from finagent.storage.message_ops import last_messages_for_user

log = logging.getLogger("finagent.kiro.conversation")


class ConversationOwnershipError(Exception):
    """Raised when a user attempts to access a conversation they do not own."""


@dataclass
class SessionResult:
    """Result of get_or_create_session.

    Attributes:
        session_id: The ACP session id bound to this conversation.
        recovery_occurred: True if session-loss recovery happened (a fresh
            session was created because the previous one could not be loaded).
        earlier_turns_context: If recovery occurred and prior messages exist,
            this contains a ``<earlier_turns>...</earlier_turns>`` block that
            the caller should prepend to the next prompt so the agent has
            conversational context.
    """

    session_id: str
    recovery_occurred: bool = False
    earlier_turns_context: str | None = None


# Number of prior messages to inject on session-loss recovery
_RECOVERY_MESSAGE_LIMIT = 10


class ConversationRouter:
    """Routes a conversation_id to its ACP session, handling lifecycle.

    Responsibilities:
    - Look up the conversation's ``acp_session_id`` via the storage layer.
    - If NULL (first turn), call ``ACPManager.new_session()`` and persist.
    - If set, call ``ACPManager.load_session()``.
    - On session-loss (load returns False), create a new session, persist it,
      and prepare an ``<earlier_turns>`` context block from the DB.
    - Enforce ownership: ``conversation.user_id == authenticated_user_id``.

    Usage::

        router = ConversationRouter(acp_manager)
        result = await router.get_or_create_session(conversation_id=42, user_id=1)
        # result.session_id is ready for ACPManager.prompt()
        # If result.recovery_occurred, emit a notice and prepend earlier_turns_context
    """

    def __init__(self, acp_manager: ACPManager) -> None:
        self._acp = acp_manager

    async def get_or_create_session(
        self, conversation_id: int, user_id: int
    ) -> SessionResult:
        """Resolve or create the ACP session for a conversation.

        Steps:
        1. Load the conversation from the DB.
        2. Assert ownership (conversation.user_id == user_id).
        3. If acp_session_id is NULL → new session, persist, return.
        4. If acp_session_id is set → load session.
           - If load succeeds → return.
           - If load fails (session lost) → new session, persist, build
             earlier_turns context, return with recovery_occurred=True.

        Args:
            conversation_id: The conversation's primary key.
            user_id: The authenticated user's id (from FastAPI auth).

        Returns:
            SessionResult with the resolved session_id and recovery metadata.

        Raises:
            ConversationOwnershipError: If the user does not own the conversation.
            ValueError: If the conversation does not exist.
            ACPSubprocessError: If the ACP subprocess is dead.
            ACPNotStartedError: If ensure_started() has not been called.
        """
        from finagent.tracing import get_tracer

        tracer = get_tracer()
        span = None
        span_cm = None
        if tracer is not None:
            span_cm = tracer.start_as_current_span(
                "chain.get_or_create_session",
                openinference_span_kind="chain",
            )
            span = span_cm.__enter__()
            span.set_attributes({
                "conversation.id": conversation_id,
                "user.id": str(user_id),
            })

        try:
            result = await self._get_or_create_session_impl(conversation_id, user_id)
            if span is not None:
                span.set_output(f"session_id={result.session_id}, recovery={result.recovery_occurred}")
            return result
        except Exception as exc:
            if span is not None:
                span.set_status("ERROR")
            raise
        finally:
            if span_cm is not None:
                span_cm.__exit__(None, None, None)

    async def _get_or_create_session_impl(
        self, conversation_id: int, user_id: int
    ) -> SessionResult:
        """Internal implementation of get_or_create_session (separated for tracing)."""
        # Step 1: Load conversation from storage
        conversation = get_conversation(conversation_id)
        if conversation is None:
            raise ValueError(f"Conversation {conversation_id} not found")

        # Step 2: Ownership check (R2.6, R6.1)
        if conversation.user_id != user_id:
            log.warning(
                "Ownership violation: user %d tried to access conversation %d "
                "owned by user %d",
                user_id,
                conversation_id,
                conversation.user_id,
            )
            raise ConversationOwnershipError(
                f"User {user_id} does not own conversation {conversation_id}"
            )

        # Step 3: No session yet — first turn on this conversation (R2.3)
        if conversation.acp_session_id is None:
            session_id = await self._acp.ensure_started()
            set_acp_session_id(conversation_id, session_id)
            log.info(
                "First turn: created session %s for conversation %d (user %d)",
                session_id, conversation_id, user_id,
            )
            # Prime the session with system+context so the model can cache the
            # prefix. Subsequent turns only send "User: {text}".
            from finagent.kiro import prompt_builder
            context_block = prompt_builder.build_context(user_id)
            async for _ in self._acp.prompt(session_id, context_block):
                pass  # drain — we don't need the response, just the cache warm-up
            # Store the hash so chat.py knows this context was already sent
            import hashlib
            set_context_hash(conversation_id, hashlib.sha1(context_block.encode()).hexdigest())
            return SessionResult(session_id=session_id)

        # Step 4: Session exists — try to load it via ensure_started (R2.4)
        # session/load happens during the initialize sequence, not as a
        # separate call.
        existing_session_id = conversation.acp_session_id

        # If already in memory (same process lifetime), reuse directly
        if self._acp.has_session(existing_session_id):
            return SessionResult(session_id=existing_session_id)

        # Try to load via ensure_started (handles initialize → session/load atomically)
        active_session_id = await self._acp.ensure_started(
            resume_session_id=existing_session_id
        )

        if active_session_id == existing_session_id:
            # Successfully loaded the old session
            log.info(
                "Resumed session %s for conversation %d",
                existing_session_id,
                conversation_id,
            )
            return SessionResult(session_id=existing_session_id)

        # Step 5: Session-loss recovery (R9.1, R9.2, R9.3, R9.5)
        # ensure_started fell back to session/new — persist the new ID
        log.warning(
            "Session-loss recovery: session %s for conversation %d could not "
            "be loaded. Using fresh session %s.",
            existing_session_id,
            conversation_id,
            active_session_id,
        )
        set_acp_session_id(conversation_id, active_session_id)

        # Build earlier_turns context from DB messages (R9.5 — never delete messages)
        earlier_turns_context = self._build_earlier_turns_context(
            user_id=user_id, conversation_id=conversation_id
        )

        return SessionResult(
            session_id=active_session_id,
            recovery_occurred=True,
            earlier_turns_context=earlier_turns_context,
        )

    def _build_earlier_turns_context(
        self, user_id: int, conversation_id: int
    ) -> str | None:
        """Build an <earlier_turns> block from the last N messages in the DB.

        Returns None if there are no prior messages to inject.
        """
        messages = last_messages_for_user(
            user_id=user_id,
            conversation_id=conversation_id,
            limit=_RECOVERY_MESSAGE_LIMIT,
        )

        if not messages:
            return None

        lines: list[str] = []
        for msg in messages:
            role = msg["role"].capitalize()
            content = msg["content"]
            lines.append(f"{role}: {content}")

        turns_text = "\n".join(lines)
        return f"<earlier_turns>\n{turns_text}\n</earlier_turns>"
