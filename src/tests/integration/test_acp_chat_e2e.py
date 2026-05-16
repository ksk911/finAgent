"""LLM E2E test: full chat turn through ACP behind ARTH_ACP_MODE=1.

Boots a temp FastAPI app with ARTH_ACP_MODE=1, a temp SQLite, and arth-test
agent installed. Authenticates via the dev-mode cookie. POSTs a real prompt
to /chat/stream that should make the agent call mf_analyze once. Asserts:
- The SSE response is well-formed and ends with [DONE]
- The user and assistant messages persist in the messages table
- A tool call record exists in the messages table

Marked @pytest.mark.e2e — skipped by default; runnable via `pytest -m e2e`.

Validates: Requirement 1.1, 1.2, 1.4, 2.3, 2.4, 3.1, 3.2, 4.1, 7.1, 7.5, 7.6, 13.1
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import pytest

# Timeout for the streaming response (seconds). LLM turns can be slow.
STREAM_TIMEOUT = 180

TEST_MCP_SECRET = "e2e-chat-test-secret-at-least-32-bytes!"


def _kiro_cli_available() -> bool:
    """Check if kiro-cli is available on PATH."""
    return shutil.which("kiro-cli") is not None


@pytest.mark.e2e
@pytest.mark.skipif(not _kiro_cli_available(), reason="kiro-cli not found on PATH")
class TestACPChatStreamE2E:
    """E2E: Full chat turn through FastAPI /chat/stream with ARTH_ACP_MODE=1.

    Uses the autouse `test_db` fixture from conftest.py which provides a fresh
    SQLite DB with a test user (id=888). The test installs a temporary
    arth-test agent config pointing the MCP server at that same DB.
    """

    # The test user ID from conftest.py's autouse test_db fixture
    TEST_USER_ID = 888

    @pytest.fixture
    def agent_config(self, test_db, tmp_path):
        """Install arth-test agent config pointing at the test DB.

        Creates a temporary ~/.kiro/agents/arth-test.json that points the
        MCP server at the test DB (from the autouse test_db fixture).
        Restores the original on teardown.
        """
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
            "description": "Arth — E2E test agent (temp DB)",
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

    @pytest.fixture
    def acp_env(self, monkeypatch):
        """Set environment variables for ACP mode."""
        monkeypatch.setenv("ARTH_ACP_MODE", "1")
        monkeypatch.setenv("ARTH_MCP_SECRET", TEST_MCP_SECRET)

    @pytest.fixture
    def conversation_for_user(self):
        """Create a conversation for the test user and return its id."""
        from finagent.storage.conversation_ops import create_conversation
        conv = create_conversation(self.TEST_USER_ID, title="E2E Chat Test")
        return conv.id

    @pytest.mark.asyncio
    async def test_chat_stream_acp_turn_with_mf_analyze(
        self, tmp_path, test_db, agent_config, acp_env,
        conversation_for_user, monkeypatch
    ):
        """POST to /chat/stream triggers an ACP turn that calls mf_analyze.

        Steps:
        1. Boot a FastAPI test client with ARTH_ACP_MODE=1
        2. Authenticate via dev-mode cookie
        3. POST a prompt that should trigger mf_analyze
        4. Assert SSE response is well-formed and ends with [DONE]
        5. Assert user message persists in messages table
        6. Assert assistant message persists in messages table
        7. Assert tool call record exists in messages table
        """
        # Reset the chat module's singleton state so it picks up our env
        import finagent.api.chat as chat_module
        monkeypatch.setattr(chat_module, "_ACP_MODE", True)
        monkeypatch.setattr(chat_module, "_acp_manager", None)
        monkeypatch.setattr(chat_module, "_conversation_router", None)

        # Patch _get_acp_manager to use arth-test agent (which has our MCP tools)
        from finagent.agent.acp_manager import ACPManager

        def _patched_get_acp_manager():
            if chat_module._acp_manager is None:
                chat_module._acp_manager = ACPManager(agent_name="arth-test")
            return chat_module._acp_manager

        monkeypatch.setattr(chat_module, "_get_acp_manager", _patched_get_acp_manager)

        # Import the app
        from finagent.main import app

        # Use httpx async client for streaming (httpx 0.28+ uses ASGITransport)
        import httpx

        transport = httpx.ASGITransport(app=app)

        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
            timeout=httpx.Timeout(STREAM_TIMEOUT),
        ) as client:
            # POST to /chat/stream with a prompt that should trigger mf_analyze
            # The prompt is crafted to make the agent use the mf_analyze tool
            prompt = (
                "I want to analyze the performance of Axis Bluechip Fund. "
                "Please use the mf_analyze tool to get its performance data."
            )

            response = await client.post(
                "/chat/stream",
                data={"query": prompt},
                cookies={"session": "arth-dev"},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )

            assert response.status_code == 200, (
                f"Expected 200, got {response.status_code}. "
                f"Body: {response.text[:500]}"
            )

            # Parse SSE events from the response
            sse_events: list[str] = []
            for line in response.text.split("\n"):
                line = line.strip()
                if line.startswith("data: "):
                    event_data = line[len("data: "):]
                    sse_events.append(event_data)

            # --- Assertion 1: SSE response is non-empty ---
            assert len(sse_events) > 0, (
                "Expected at least one SSE event in the response"
            )

            # --- Assertion 2: Response ends with [DONE] ---
            assert sse_events[-1] == "[DONE]", (
                f"Expected last SSE event to be [DONE], got: '{sse_events[-1]}'. "
                f"All events ({len(sse_events)}): {sse_events[-5:]}"
            )

            # --- Assertion 3: No [DONE] before the final position ---
            done_positions = [
                i for i, e in enumerate(sse_events) if e == "[DONE]"
            ]
            assert len(done_positions) == 1, (
                f"Expected exactly one [DONE], found at positions: {done_positions}"
            )

            # --- Assertion 4: Contains text content (agent response) ---
            text_events = [
                e for e in sse_events
                if not e.startswith("[") and e != "[DONE]"
            ]
            assert len(text_events) > 0, (
                f"Expected at least one text chunk from the agent. "
                f"All events: {sse_events}"
            )

            # --- Assertion 5: No [ERROR] events ---
            error_events = [e for e in sse_events if e.startswith("[ERROR]")]
            assert len(error_events) == 0, (
                f"Unexpected error events: {error_events}"
            )

        # --- Assertions on DB persistence ---
        from finagent.storage.message_ops import load_messages

        conversation_id = conversation_for_user
        messages = load_messages(conversation_id, limit=50)

        # --- Assertion 6: User message persists (R3.1) ---
        user_msgs = [m for m in messages if m["role"] == "user"]
        assert len(user_msgs) >= 1, (
            f"Expected at least 1 user message in DB, got {len(user_msgs)}. "
            f"All messages: {messages}"
        )
        # The user message should contain our prompt text
        user_content = user_msgs[-1]["content"]
        assert "Axis Bluechip" in user_content or "mf_analyze" in user_content, (
            f"User message doesn't match prompt. Got: '{user_content}'"
        )

        # --- Assertion 7: Assistant message persists (R3.2) ---
        assistant_msgs = [m for m in messages if m["role"] == "assistant"]
        assert len(assistant_msgs) >= 1, (
            f"Expected at least 1 assistant message in DB, got {len(assistant_msgs)}. "
            f"All messages: {messages}"
        )
        # The assistant message should have some content
        assert len(assistant_msgs[-1]["content"]) > 0, (
            "Assistant message content is empty"
        )

        # --- Assertion 8: Tool call record exists (R3.2) ---
        tool_msgs = [m for m in messages if m["role"] == "tool"]
        assert len(tool_msgs) >= 1, (
            f"Expected at least 1 tool call record in DB, got {len(tool_msgs)}. "
            f"All messages: {messages}"
        )
        # Verify the tool call metadata references mf_analyze
        tool_meta = tool_msgs[-1].get("metadata", {})
        tool_calls = tool_meta.get("tool_calls", [])
        if tool_calls:
            # Check both 'kind' and 'title' fields for mf_analyze reference
            tool_identifiers = []
            for tc in tool_calls:
                kind = tc.get("kind") or ""
                title = tc.get("title") or ""
                tool_identifiers.append(f"{kind}|{title}")
            assert any(
                "mf_analyze" in ident or "mutual fund" in ident.lower()
                for ident in tool_identifiers
            ), (
                f"Expected mf_analyze in tool call identifiers, got: {tool_identifiers}. "
                f"Full tool_calls: {tool_calls}"
            )

        # Cleanup: shut down the ACP manager if it was started
        if chat_module._acp_manager is not None:
            await chat_module._acp_manager.shutdown()
            chat_module._acp_manager = None
            chat_module._conversation_router = None
