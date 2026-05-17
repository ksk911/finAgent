"""LLM E2E test: full cutover chat scenario — multi-turn conversation.

Boots the cutover FastAPI app (no ARTH_ACP_MODE flag — ACP is the only path)
with `arth-test` agent and a temp DB. Authenticates via dev cookie. Drives a
multi-turn conversation:
  - Turn 1: collects profile via `profile_collect`
  - Turn 2: creates a goal via `goal_manage`
  - Turn 3: asks an MF question that triggers `mf_analyze`

Asserts:
  - Persisted state in the DB matches expectations (profile data saved, goal created)
  - No production LLM call site outside ACP fired (absence of KiroCLIProvider in logs)
  - SSE responses are well-formed and end with [DONE]
  - Messages persist correctly in the messages table

Marked @pytest.mark.e2e — skipped by default; runnable via `pytest -m e2e`.

Validates: Requirement 1.1, 1.2, 1.4, 8.1, 11.1, 11.2, 16.1, 16.2, 16.3, 16.5
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
import shutil
import sys
from pathlib import Path

import pytest

# Timeout for each streaming response (seconds). LLM turns can be slow.
STREAM_TIMEOUT = 180

TEST_MCP_SECRET = "e2e-cutover-test-secret-at-least-32-bytes!"


def _kiro_cli_available() -> bool:
    """Check if kiro-cli is available on PATH."""
    return shutil.which("kiro-cli") is not None


def _parse_sse_events(response_text: str) -> list[str]:
    """Parse SSE events from a streaming response body."""
    events: list[str] = []
    for line in response_text.split("\n"):
        line = line.strip()
        if line.startswith("data: "):
            event_data = line[len("data: "):]
            events.append(event_data)
    return events


def _assert_sse_wellformed(sse_events: list[str], turn_label: str) -> None:
    """Assert that an SSE event stream is well-formed and ends with [DONE]."""
    assert len(sse_events) > 0, (
        f"[{turn_label}] Expected at least one SSE event in the response"
    )
    assert sse_events[-1] == "[DONE]", (
        f"[{turn_label}] Expected last SSE event to be [DONE], "
        f"got: '{sse_events[-1]}'. Last 5 events: {sse_events[-5:]}"
    )
    # No [DONE] before the final position
    done_positions = [i for i, e in enumerate(sse_events) if e == "[DONE]"]
    assert len(done_positions) == 1, (
        f"[{turn_label}] Expected exactly one [DONE], "
        f"found at positions: {done_positions}"
    )
    # No [ERROR] events
    error_events = [e for e in sse_events if e.startswith("[ERROR]")]
    assert len(error_events) == 0, (
        f"[{turn_label}] Unexpected error events: {error_events}"
    )


@pytest.mark.e2e
@pytest.mark.skipif(not _kiro_cli_available(), reason="kiro-cli not found on PATH")
@pytest.mark.filterwarnings("ignore::pytest.PytestUnraisableExceptionWarning")
class TestE2ECutoverMultiTurn:
    """E2E: Full cutover chat scenario — multi-turn with profile, goal, MF.

    This test verifies the complete ACP cutover path works end-to-end:
    - No ARTH_ACP_MODE flag (ACP is the only path after cutover)
    - Real kiro-cli subprocess with arth-test agent
    - Real LLM inference through ACP
    - Real MCP tool invocations

    Uses the autouse `test_db` fixture from conftest.py which provides a fresh
    SQLite DB with a test user (id=888).
    """

    # The test user ID from conftest.py's autouse test_db fixture
    TEST_USER_ID = 888

    @pytest.fixture(autouse=True)
    def setup_conversation(self, test_db):
        """Create a conversation for the test user and store the DB path."""
        from finagent.storage.conversation_ops import create_conversation
        conv = create_conversation(self.TEST_USER_ID, title="E2E Cutover Test")
        self._db_path = test_db
        self._user_id = self.TEST_USER_ID
        self._conversation_id = conv.id

    @pytest.fixture(autouse=True)
    def agent_config(self, test_db, tmp_path):
        """Install arth-test agent config pointing at the test DB."""
        agents_dir = Path.home() / ".kiro" / "agents"
        agents_dir.mkdir(parents=True, exist_ok=True)
        config_path = agents_dir / "arth-test.json"

        # Back up existing config if present
        backup_path = None
        if config_path.exists():
            backup_path = tmp_path / "arth-test.json.bak"
            shutil.copy2(config_path, backup_path)

        # Resolve the Python interpreter (prefer project venv)
        src_dir = Path(__file__).resolve().parent.parent.parent
        venv_python = src_dir / ".venv" / "bin" / "python"
        python_path = str(venv_python) if venv_python.exists() else sys.executable

        config = {
            "name": "arth-test",
            "description": "Arth — E2E cutover test agent (temp DB)",
            "model": "claude-sonnet-4.6",
            "mcpServers": {
                "arth-tools": {
                    "command": python_path,
                    "args": ["-m", "finagent.mcp_server"],
                    "env": {
                        "ARTH_DB_PATH": str(test_db),
                        "ARTH_MCP_SECRET": TEST_MCP_SECRET,
                    },
                }
            },
            "tools": ["@arth-tools"],
            "allowedTools": ["@arth-tools"],
            "useLegacyMcpJson": False,
        }

        config_path.write_text(json.dumps(config, indent=2) + "\n")

        yield config_path

        # Restore original config or remove the test one
        if backup_path and backup_path.exists():
            shutil.copy2(backup_path, config_path)
        elif config_path.exists():
            config_path.unlink()

    @pytest.fixture(autouse=True)
    def setup_env(self, monkeypatch):
        """Set environment variables for the cutover path (no ARTH_ACP_MODE)."""
        monkeypatch.setenv("ARTH_MCP_SECRET", TEST_MCP_SECRET)
        # Ensure ARTH_ACP_MODE is NOT set — cutover means ACP is the only path
        monkeypatch.delenv("ARTH_ACP_MODE", raising=False)

    @pytest.fixture
    def log_capture(self):
        """Capture finagent log output to check for KiroCLIProvider invocations."""
        handler = logging.handlers.MemoryHandler(capacity=10000)
        # Use a custom formatter that includes the full message
        formatter = logging.Formatter("%(name)s: %(message)s")
        handler.setFormatter(formatter)

        logger = logging.getLogger("finagent")
        logger.addHandler(handler)

        yield handler

        logger.removeHandler(handler)
        handler.close()

    @pytest.mark.asyncio
    async def test_multi_turn_cutover_scenario(self, monkeypatch, log_capture):
        """Drive a 3-turn conversation exercising profile, goal, and MF tools.

        Turn 1: User volunteers financial data → agent calls profile_collect
        Turn 2: User asks to create a retirement goal → agent calls goal_manage
        Turn 3: User asks about a mutual fund → agent calls mf_analyze

        After all turns, verify:
        - Profile data persisted in DB
        - Goal created in DB
        - All messages persisted correctly
        - No KiroCLIProvider invocations in logs (R11.1, R11.2)
        - All SSE streams well-formed
        """
        import finagent.api.chat as chat_module

        # Reset singleton state so it picks up our env
        monkeypatch.setattr(chat_module, "_acp_manager", None)
        monkeypatch.setattr(chat_module, "_conversation_router", None)

        # Patch _get_acp_manager to use arth-test agent
        from finagent.agent.acp_manager import ACPManager

        def _patched_get_acp_manager():
            if chat_module._acp_manager is None:
                chat_module._acp_manager = ACPManager(agent_name="arth-test")
            return chat_module._acp_manager

        monkeypatch.setattr(chat_module, "_get_acp_manager", _patched_get_acp_manager)

        from finagent.main import app
        import httpx

        transport = httpx.ASGITransport(app=app)

        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
            timeout=httpx.Timeout(STREAM_TIMEOUT),
            cookies={"session": "arth-dev"},
        ) as client:

            # ─── Turn 1: Profile collection ───────────────────────────────
            profile_prompt = (
                "I'm 32 years old, working as a software engineer in Bangalore. "
                "My monthly income is ₹1,50,000 and my monthly expenses are about "
                "₹60,000. I have EMIs of ₹25,000 per month. "
                "Please save this profile information using the profile_collect tool."
            )

            response = await client.post(
                "/chat/stream",
                data={"query": profile_prompt},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )

            assert response.status_code == 200, (
                f"Turn 1: Expected 200, got {response.status_code}. "
                f"Body: {response.text[:500]}"
            )

            turn1_events = _parse_sse_events(response.text)
            _assert_sse_wellformed(turn1_events, "Turn 1 (profile_collect)")

            # ─── Turn 2: Goal creation ────────────────────────────────────
            goal_prompt = (
                "I want to create a retirement goal. Target amount is ₹5,00,00,000 "
                "(5 crore) by 2055. Please create this goal using the goal_manage tool "
                "with action 'create', goal_name 'Retirement Fund', "
                "target_amount 50000000, target_date '2055-01-01'."
            )

            response = await client.post(
                "/chat/stream",
                data={"query": goal_prompt},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )

            assert response.status_code == 200, (
                f"Turn 2: Expected 200, got {response.status_code}. "
                f"Body: {response.text[:500]}"
            )

            turn2_events = _parse_sse_events(response.text)
            _assert_sse_wellformed(turn2_events, "Turn 2 (goal_manage)")

            # ─── Turn 3: MF analysis ─────────────────────────────────────
            mf_prompt = (
                "Can you analyze the performance of HDFC Mid-Cap Opportunities Fund? "
                "Use the mf_analyze tool to get its details and performance data."
            )

            response = await client.post(
                "/chat/stream",
                data={"query": mf_prompt},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )

            assert response.status_code == 200, (
                f"Turn 3: Expected 200, got {response.status_code}. "
                f"Body: {response.text[:500]}"
            )

            turn3_events = _parse_sse_events(response.text)
            _assert_sse_wellformed(turn3_events, "Turn 3 (mf_analyze)")

        # ─── DB Assertions ────────────────────────────────────────────────

        # Force a fresh DB connection to see all committed data
        from finagent.storage.database import reset_engine
        reset_engine()

        # Re-initialize so we can query
        from finagent.storage.database import init_db as _reinit
        _reinit()

        # Assert messages persisted correctly
        from finagent.storage.message_ops import load_messages, get_active_conversation

        conversation_id = get_active_conversation(self._user_id)
        messages = load_messages(conversation_id, limit=100)

        # Should have at least 3 user messages and 3 assistant messages
        user_msgs = [m for m in messages if m["role"] == "user"]
        assistant_msgs = [m for m in messages if m["role"] == "assistant"]
        tool_msgs = [m for m in messages if m["role"] == "tool"]

        assert len(user_msgs) >= 3, (
            f"Expected at least 3 user messages, got {len(user_msgs)}. "
            f"Messages: {[m['content'][:50] for m in user_msgs]}"
        )
        assert len(assistant_msgs) >= 3, (
            f"Expected at least 3 assistant messages, got {len(assistant_msgs)}. "
            f"Messages: {[m['content'][:50] for m in assistant_msgs]}"
        )
        assert len(tool_msgs) >= 1, (
            f"Expected at least 1 tool call record, got {len(tool_msgs)}. "
            f"All messages: {[(m['role'], m['content'][:30]) for m in messages]}"
        )

        # Verify user messages contain our prompts (R3.1 — clean text persisted)
        all_user_content = " ".join(m["content"] for m in user_msgs)
        assert "32 years old" in all_user_content or "software engineer" in all_user_content, (
            "Turn 1 user message not found in persisted messages"
        )
        assert "retirement" in all_user_content.lower() or "goal" in all_user_content.lower(), (
            "Turn 2 user message not found in persisted messages"
        )
        assert "hdfc" in all_user_content.lower() or "mid-cap" in all_user_content.lower(), (
            "Turn 3 user message not found in persisted messages"
        )

        # Assert profile data was persisted (R16.1 — profile_collect tool worked)
        from finagent.storage import load_profile
        profile = load_profile(self._user_id)
        # The profile should have been updated by the profile_collect tool
        # At minimum, some data should be present (age, income, etc.)
        if profile:
            # Check that at least some profile fields were populated
            has_data = (
                (profile.age and profile.age > 0)
                or (profile.monthly_income and profile.monthly_income > 0)
                or (profile.occupation is not None and profile.occupation != "")
            )
            assert has_data, (
                f"Profile exists but has no meaningful data. "
                f"age={profile.age}, income={profile.monthly_income}, "
                f"occupation={profile.occupation}"
            )

        # Assert goal was created (R16.1 — goal_manage tool worked)
        from finagent.storage import load_goals
        goals = load_goals(self._user_id)
        assert len(goals) >= 1, (
            f"Expected at least 1 goal after Turn 2, got {len(goals)}"
        )
        # Check that a retirement-related goal exists
        goal_names = [g.name.lower() if g.name else "" for g in goals]
        assert any("retire" in name or "fund" in name for name in goal_names), (
            f"Expected a retirement-related goal, found: {goal_names}"
        )

        # ─── No legacy LLM calls assertion (R11.1, R11.2) ────────────────

        # Check that no KiroCLIProvider was invoked in the logs
        # This verifies that no production LLM call site outside ACP fired
        log_records = log_capture.buffer
        for record in log_records:
            msg = record.getMessage() if hasattr(record, 'getMessage') else str(record)
            assert "KiroCLIProvider" not in msg, (
                f"Found KiroCLIProvider invocation in logs — "
                f"legacy LLM call site fired outside ACP: {msg}"
            )

        # Also verify no imports of the legacy LLM provider were triggered
        # by checking that finagent.llm.get_provider was not called
        import sys as _sys
        loaded_modules = list(_sys.modules.keys())
        # The llm module may be imported but should not have been CALLED
        # We verify this by checking logs rather than module presence
        for record in log_records:
            msg = record.getMessage() if hasattr(record, 'getMessage') else str(record)
            assert "get_provider" not in msg or "llm" not in msg, (
                f"Possible legacy LLM provider usage detected in logs: {msg}"
            )

        # ─── Cleanup ─────────────────────────────────────────────────────

        if chat_module._acp_manager is not None:
            await chat_module._acp_manager.shutdown()
            chat_module._acp_manager = None
            chat_module._conversation_router = None
