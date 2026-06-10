"""ACPManager — owns one long-running kiro-cli ACP subprocess per FastAPI worker.

Multiplexes many ACP sessions (one per active conversation) over a single
kiro-cli process via JSON-RPC on stdio.

Concurrency model:
- A single writer task drains writes from an asyncio.Queue (serialises all
  outbound JSON-RPC messages).
- A single reader task reads newline-delimited JSON from stdout and demuxes
  responses/notifications by JSON-RPC id or sessionId into per-request queues.

Failure handling:
- On EOF / non-zero subprocess exit, all in-flight sessions are marked as
  needing reload, an exception is raised to in-flight prompt() callers, and
  the next ensure_started() call respawns the subprocess.

Validates: Requirement 1.1, 1.2, 1.4, 9.1, 10.1
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, AsyncIterator

log = logging.getLogger("finagent.kiro.acp_manager")


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------


class SessionState(Enum):
    """Lifecycle state of an ACP session."""

    IDLE = "idle"  # Pre-registered, awaiting server confirmation
    ACTIVE = "active"
    NEEDS_RELOAD = "needs_reload"
    CLOSED = "closed"


@dataclass
class ACPEvent:
    """A single event from an ACP session/update notification or final result.

    Attributes:
        kind: The event kind — one of "tool_call_chunk", "tool_call",
              "tool_call_update", "agent_message_chunk", "end_turn",
              "metadata", or "error".
        data: The raw event payload dict.
        session_id: The session this event belongs to.
    """

    kind: str
    data: dict[str, Any]
    session_id: str


@dataclass
class _SessionEntry:
    """Internal bookkeeping for a tracked ACP session."""

    session_id: str
    state: SessionState = SessionState.ACTIVE
    # Per-prompt event queue — populated by the reader, consumed by prompt()
    event_queue: asyncio.Queue[ACPEvent | None] = field(default_factory=asyncio.Queue)
    # Monotonic timestamp of last activity (prompt start or end_turn received)
    last_active_at: float = field(default_factory=time.monotonic)
    # True while a prompt() call is in flight on this session
    in_flight: bool = False


class ACPSubprocessError(Exception):
    """Raised when the kiro-cli subprocess exits unexpectedly."""


class ACPSessionLostError(Exception):
    """Raised when a session cannot be loaded (session/load returned error)."""


class ACPNotStartedError(Exception):
    """Raised when an operation is attempted before ensure_started()."""


# ---------------------------------------------------------------------------
# ACPManager
# ---------------------------------------------------------------------------


class ACPManager:
    """Owns one long-running ``kiro-cli acp --agent arth`` subprocess.

    One instance per FastAPI worker. Multiplexes many ACP sessions over the
    single subprocess via JSON-RPC on stdio.

    Usage::

        mgr = ACPManager()
        await mgr.ensure_started()
        session_id = await mgr.new_session()
        async for event in mgr.prompt(session_id, "<context>...</context>\\nUser: hi"):
            ...  # ACPEvent instances
        await mgr.shutdown()
    """

    def __init__(
        self,
        *,
        agent_name: str | None = None,
        cwd: str | None = None,
        extra_env: dict[str, str] | None = None,
        max_sessions: int = 50,
        idle_timeout_s: float = 600.0,
    ) -> None:
        """
        Args:
            agent_name: The agent name passed to ``kiro-cli acp --agent <name>``.
                        Defaults to the ``ARTH_AGENT_NAME`` env var, or "arth".
            cwd: Stable working directory for the subprocess (R12 #2).
                 Defaults to the value of ``ARTH_ACP_CWD`` env var, or the
                 current working directory if unset.
            extra_env: Additional environment variables injected into the
                       subprocess.
            max_sessions: Maximum number of sessions to keep in memory before
                          evicting the least-recently-used idle sessions.
            idle_timeout_s: Seconds of inactivity after which a session becomes
                           eligible for eviction (default 10 minutes).
        """
        self._agent_name = agent_name or os.environ.get("ARTH_AGENT_NAME", "arth")
        self._cwd = cwd or os.environ.get("ARTH_ACP_CWD") or os.getcwd()
        self._extra_env = extra_env or {}
        self._max_sessions = max_sessions
        self._idle_timeout_s = idle_timeout_s

        # Log resolved agent_name at construction time so we can verify which
        # agent the FastAPI worker is configured to spawn before any request
        # actually triggers the lazy spawn in ensure_started().
        log.info(
            "ACPManager constructed: agent_name=%r (arg=%r, env ARTH_AGENT_NAME=%r), "
            "cwd=%r (arg=%r, env ARTH_ACP_CWD=%r)",
            self._agent_name,
            agent_name,
            os.environ.get("ARTH_AGENT_NAME"),
            self._cwd,
            cwd,
            os.environ.get("ARTH_ACP_CWD"),
        )

        # Subprocess handles
        self._proc: asyncio.subprocess.Process | None = None
        self._started = False

        # JSON-RPC request id counter
        self._next_id = 0

        # Writer queue — all outbound messages go through here
        self._write_queue: asyncio.Queue[bytes] = asyncio.Queue()

        # Pending RPC responses: id -> Future[dict]
        self._pending_responses: dict[int, asyncio.Future[dict]] = {}

        # Active prompt streams: JSON-RPC id -> session_id mapping
        self._prompt_request_sessions: dict[int, str] = {}

        # In-flight tool calls: tool_call_id -> dict with title/input/start_ts.
        # Lets tool_call_update logs reference the original input + duration
        # without the operator having to grep across multiple lines by id.
        # Bounded implicitly by ACP's per-turn lifecycle; cleaned on terminal
        # status (completed / failed / canceled).
        self._inflight_tool_calls: dict[str, dict] = {}

        # Session registry
        self._sessions: dict[str, _SessionEntry] = {}

        # Background tasks
        self._reader_task: asyncio.Task | None = None
        self._writer_task: asyncio.Task | None = None

        # Lock for ensure_started to prevent concurrent spawns
        self._start_lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def ensure_started(self, resume_session_id: str | None = None) -> str:
        """Spawn subprocess if needed, initialize, and create/load a session.

        initialize → session/load (or session/new) as one atomic sequence.
        kiro-cli expects session creation immediately after initialize.

        Args:
            resume_session_id: If provided, attempt to load this session.
                If the file doesn't exist or load fails, falls back to
                session/new.

        Returns:
            The active session_id (either loaded or newly created).
        """
        async with self._start_lock:
            if self._started and self._proc and self._proc.returncode is None:
                # Already running — if we have a session for this ID, return it
                if resume_session_id and resume_session_id in self._sessions:
                    return resume_session_id
                # If we need a new session on an already-running process
                if resume_session_id is None:
                    session_id = await self._create_session()
                    await self._set_mode(session_id, self._agent_name)
                    return session_id
                # Need to load a session on running process — try it
                loaded = await self._try_load_session(resume_session_id)
                if loaded:
                    return resume_session_id
                # Load failed — create new
                session_id = await self._create_session()
                await self._set_mode(session_id, self._agent_name)
                return session_id

            # Not started — spawn and initialize with session
            return await self._spawn_and_initialize(resume_session_id)

    async def new_session(self) -> str:
        """Create a new ACP session. Returns the sessionId.

        Raises:
            ACPNotStartedError: If ensure_started() has not been called.
            ACPSubprocessError: If the subprocess is dead.
        """
        return await self._create_session()

    async def load_session(self, session_id: str) -> bool:
        """Load an existing ACP session by id.

        Returns True if the session was loaded successfully, False if the
        session was not found (triggering session-loss recovery in the caller).

        Raises:
            ACPNotStartedError: If ensure_started() has not been called.
            ACPSubprocessError: If the subprocess is dead.
        """
        return await self._try_load_session(session_id)

    async def prompt(
        self, session_id: str, wrapped_text: str
    ) -> AsyncIterator[ACPEvent]:
        """Send a prompt to an ACP session and yield events until end_turn.

        This is an async generator that yields ACPEvent instances as they
        arrive from kiro-cli. The final event will have kind="end_turn".

        Args:
            session_id: The ACP session to prompt.
            wrapped_text: The fully-wrapped prompt text (context + user text).

        Yields:
            ACPEvent instances (tool_call, tool_call_update,
            agent_message_chunk, end_turn, metadata).

        Raises:
            ACPNotStartedError: If ensure_started() has not been called.
            ACPSubprocessError: If the subprocess dies mid-turn.
            KeyError: If the session_id is not tracked.
        """
        from finagent.tracing import get_tracer

        self._assert_alive()

        entry = self._sessions.get(session_id)
        if entry is None:
            raise KeyError(f"Session {session_id} is not tracked by ACPManager")
        if entry.state == SessionState.NEEDS_RELOAD:
            raise ACPSessionLostError(
                f"Session {session_id} needs reload (subprocess restarted)"
            )

        # Fresh event queue for this prompt turn
        entry.event_queue = asyncio.Queue()
        entry.in_flight = True
        entry.last_active_at = time.monotonic()

        req_id = self._alloc_id()
        self._prompt_request_sessions[req_id] = session_id

        # Log the prompt (truncated for readability)
        user_text = wrapped_text.split("User: ", 1)[-1][:80] if "User: " in wrapped_text else wrapped_text[:80]
        log.info("💬 [ACP] prompt → session %s: \"%s...\"", session_id[:8], user_text)

        await self._send_request(req_id, "session/prompt", {
            "sessionId": session_id,
            "prompt": [{"type": "text", "text": wrapped_text}],
        })

        # --- Tracing: wrap the event yield loop in an LLM span ---
        tracer = get_tracer()
        span = None
        span_cm = None
        if tracer is not None:
            span_cm = tracer.start_as_current_span(
                "acp.prompt",
                openinference_span_kind="llm",
            )
            span = span_cm.__enter__()
            span.set_input(user_text)
            span.set_attributes({
                "session.id": session_id,
                "acp.session_id": session_id,
            })

        # Yield events until we get end_turn or None (subprocess died)
        output_chunks: list[str] = []
        try:
            while True:
                event = await asyncio.wait_for(
                    entry.event_queue.get(), timeout=120.0
                )
                if event is None:
                    # Sentinel: subprocess died or turn ended abnormally
                    if span is not None:
                        span.set_status("ERROR")
                        span_cm.__exit__(None, None, None)
                        span = None  # prevent double-exit in finally
                        span_cm = None
                    raise ACPSubprocessError(
                        f"Subprocess died during prompt on session {session_id}"
                    )
                # Accumulate text output for tracing
                if span is not None and event.kind == "agent_message_chunk":
                    content = event.data.get("content")
                    if isinstance(content, dict):
                        text = content.get("text", "")
                    elif isinstance(content, str):
                        text = content
                    else:
                        text = ""
                    if text:
                        output_chunks.append(text)
                yield event
                if event.kind == "end_turn":
                    break
        finally:
            entry.in_flight = False
            entry.last_active_at = time.monotonic()
            self._prompt_request_sessions.pop(req_id, None)
            # Finalize the tracing span
            if span_cm is not None:
                if output_chunks:
                    span.set_output("".join(output_chunks)[:2000])
                span_cm.__exit__(None, None, None)

    async def shutdown(self) -> None:
        """Gracefully shut down the subprocess and background tasks."""
        self._started = False

        if self._writer_task and not self._writer_task.done():
            self._writer_task.cancel()
        if self._reader_task and not self._reader_task.done():
            self._reader_task.cancel()
        if hasattr(self, '_stderr_task') and self._stderr_task and not self._stderr_task.done():
            self._stderr_task.cancel()

        if self._proc and self._proc.returncode is None:
            try:
                self._proc.terminate()
                await asyncio.wait_for(self._proc.wait(), timeout=5.0)
            except (asyncio.TimeoutError, ProcessLookupError):
                try:
                    self._proc.kill()
                except ProcessLookupError:
                    pass

        self._proc = None
        self._sessions.clear()
        self._pending_responses.clear()
        self._prompt_request_sessions.clear()
        log.info("shutdown: ACPManager stopped")

    async def release_session(self, session_id: str) -> None:
        """Remove a session from in-memory tracking without contacting kiro-cli.

        The session file on disk remains intact and can be re-loaded later
        via load_session(). This frees the in-memory event queue and stops
        the demuxer from routing events to it.

        Safe to call on sessions that are not tracked (no-op).
        """
        entry = self._sessions.pop(session_id, None)
        if entry:
            entry.state = SessionState.CLOSED
            log.debug("release_session: released %s from memory", session_id)

    async def close_session(self, session_id: str) -> None:
        """Close an ACP session on kiro-cli and release it locally.

        Sends ``session/close`` to kiro-cli so it drops the session from its
        RAM. The session file on disk remains and can be re-loaded later.
        After this call the session is no longer tracked in memory.

        Best-effort: if kiro-cli doesn't respond or the subprocess is dead,
        the session is still released locally without raising.
        """
        if self.is_alive:
            try:
                req_id = self._alloc_id()
                await self._send_request(req_id, "session/close", {
                    "sessionId": session_id,
                })
                await self._wait_response(req_id, timeout=5.0)
            except (ACPSubprocessError, ACPNotStartedError):
                pass  # Best-effort — still release locally

        entry = self._sessions.pop(session_id, None)
        if entry:
            entry.state = SessionState.CLOSED
        log.info("close_session: closed and released %s", session_id)

    async def _evict_idle_sessions(self, skip_session_id: str | None = None) -> None:
        """Evict least-recently-used idle sessions when over max_sessions.

        Called automatically after new_session() and load_session(). Evicts
        sessions that are:
        - Not currently in-flight (no active prompt() call)
        - Not the session that was just created/loaded (skip_session_id)
        - Idle longer than idle_timeout_s
        - Sorted oldest-first until we're back under max_sessions

        Evicted sessions are released locally (release_session). They can
        still be re-loaded from disk on the next request.
        """
        if len(self._sessions) <= self._max_sessions:
            return

        now = time.monotonic()
        # Collect eviction candidates: idle and not in-flight
        candidates: list[tuple[float, str]] = []
        for sid, entry in self._sessions.items():
            if sid == skip_session_id:
                continue
            if entry.in_flight:
                continue
            if entry.state != SessionState.ACTIVE:
                continue
            idle_duration = now - entry.last_active_at
            if idle_duration >= self._idle_timeout_s:
                candidates.append((entry.last_active_at, sid))

        # Sort by last_active_at ascending (oldest first)
        candidates.sort()

        # Evict until we're at or below max_sessions
        evict_count = len(self._sessions) - self._max_sessions
        for _, sid in candidates[:evict_count]:
            await self.release_session(sid)
            log.info("_evict_idle_sessions: evicted idle session %s", sid)

    @property
    def active_session_count(self) -> int:
        """Number of sessions currently tracked in memory."""
        return len(self._sessions)

    @property
    def is_alive(self) -> bool:
        """True if the subprocess is running."""
        return (
            self._started
            and self._proc is not None
            and self._proc.returncode is None
        )

    # ------------------------------------------------------------------
    # Internal — subprocess lifecycle
    # ------------------------------------------------------------------

    async def _spawn_and_initialize(self, resume_session_id: str | None = None) -> str:
        """Spawn kiro-cli, run initialize, then create/load session.

        initialize → session/load or session/new as one atomic sequence
        right after process spawn.

        Returns the active session_id.
        """
        # Build environment: inherit current env + inject extras
        env = os.environ.copy()
        env.update(self._extra_env)

        # Pre-flight: log everything that affects which agent kiro-cli will load.
        # If kiro-cli silently falls back to a default agent (e.g. session file
        # ends up tagged "kiro_default"), this is the data we need to diagnose.
        from pathlib import Path
        import shutil

        agent_file = Path(env.get("HOME", os.path.expanduser("~"))) / ".kiro" / "agents" / f"{self._agent_name}.json"
        agent_file_exists = agent_file.exists()
        agent_file_size = agent_file.stat().st_size if agent_file_exists else 0
        kiro_cli_path = shutil.which("kiro-cli", path=env.get("PATH"))

        argv = [
            "kiro-cli",
            "acp",
            "--agent",
            self._agent_name,
            "--trust-all-tools",
        ]

        log.info(
            "Spawning kiro-cli: argv=%r cwd=%s HOME=%s PATH=%s "
            "kiro_cli_resolved=%s agent_file=%s exists=%s size=%d",
            argv,
            self._cwd,
            env.get("HOME"),
            env.get("PATH"),
            kiro_cli_path,
            agent_file,
            agent_file_exists,
            agent_file_size,
        )

        if not agent_file_exists:
            log.error(
                "Agent config file is MISSING at %s — kiro-cli will fall back "
                "to its built-in default agent (no MCP tools). Run "
                "scripts/install_arth_agent.py to create it.",
                agent_file,
            )

        self._proc = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=self._cwd,
            env=env,
            limit=10 * 1024 * 1024,  # 10MB line buffer — kiro-cli emits large JSON-RPC lines
        )

        log.info(
            "kiro-cli subprocess spawned: pid=%s agent=%s",
            self._proc.pid,
            self._agent_name,
        )

        # Reset state
        self._next_id = 0
        self._pending_responses.clear()
        self._prompt_request_sessions.clear()
        self._write_queue = asyncio.Queue()

        # Start background tasks
        self._reader_task = asyncio.create_task(
            self._reader_loop(), name="acp-reader"
        )
        self._writer_task = asyncio.create_task(
            self._writer_loop(), name="acp-writer"
        )
        self._stderr_task = asyncio.create_task(
            self._stderr_loop(), name="acp-stderr"
        )

        # Step 1: Send initialize
        req_id = self._alloc_id()
        await self._send_request(req_id, "initialize", {
            "protocolVersion": 1,
            "clientCapabilities": {
                "fs": {"readTextFile": True, "writeTextFile": True},
                "terminal": True,
            },
            "clientInfo": {"name": "finagent-acp", "version": "0.1.0"},
        })

        # Wait for initialize response
        response = await self._wait_response(req_id, timeout=30.0)
        if "error" in response:
            raise ACPSubprocessError(
                f"initialize failed: {response['error']}"
            )

        result = response.get("result", {})
        can_load_session = result.get("agentCapabilities", {}).get("loadSession", False)
        agent_info = result.get("agentInfo") or result.get("serverInfo") or {}
        log.info(
            "ACPManager initialized (protocol version %s, loadSession=%s, agentInfo=%r, "
            "agentCapabilities=%r)",
            result.get("protocolVersion", "?"),
            can_load_session,
            agent_info,
            result.get("agentCapabilities"),
        )

        self._started = True

        # Step 2: Try session/load if we have a resume ID
        from pathlib import Path
        session_id: str | None = None

        if resume_session_id and can_load_session:
            session_file = Path.home() / ".kiro" / "sessions" / "cli" / f"{resume_session_id}.json"
            if session_file.exists():
                # Pre-register the session entry so that any session/update
                # notifications arriving while we await the load response
                # get queued instead of dropped as "unknown session".
                self._sessions[resume_session_id] = _SessionEntry(
                    session_id=resume_session_id,
                    state=SessionState.IDLE,
                )
                try:
                    load_req_id = self._alloc_id()
                    await self._send_request(load_req_id, "session/load", {
                        "sessionId": resume_session_id,
                        "cwd": self._cwd,
                        "mcpServers": [],
                        "_meta": {"_kiro.dev/session_file": str(session_file)},
                    })
                    load_response = await self._wait_response(load_req_id, timeout=60.0)

                    if "error" in load_response:
                        # Load failed — remove the pre-registered entry
                        del self._sessions[resume_session_id]
                        log.warning(
                            "session/load failed for %s: %s — falling back to session/new",
                            resume_session_id,
                            load_response.get("error"),
                        )
                    else:
                        # Per ACP spec, session/load responds after replaying
                        # all conversation history via session/update notifications.
                        # A successful response may be null, {}, or contain modes/sessionId.
                        session_id = resume_session_id
                        self._sessions[session_id].state = SessionState.ACTIVE
                        log.info("Session resumed: %s", session_id)
                except (ACPSubprocessError, asyncio.TimeoutError) as exc:
                    # Load failed — remove the pre-registered entry
                    self._sessions.pop(resume_session_id, None)
                    log.warning(
                        "session/load failed for %s (%s), falling back to session/new",
                        resume_session_id,
                        exc,
                    )
            else:
                log.info("Session file missing for %s, skipping load", resume_session_id)

        # Step 3: Create new session if load didn't succeed
        if session_id is None:
            session_id = await self._create_session()

        # Step 4: Drain any MCP server init notifications (give 2s)
        await self._drain_notifications(duration=2.0)

        return session_id

    async def _create_session(self) -> str:
        """Create a new ACP session on the running subprocess. Returns sessionId."""
        self._assert_alive()
        req_id = self._alloc_id()
        params = {
            "cwd": self._cwd,
            "mcpServers": [],
        }
        log.info(
            "_create_session: sending session/new request: "
            "req_id=%d method='session/new' params=%r "
            "agent_name=%r subprocess_pid=%s",
            req_id,
            params,
            self._agent_name,
            self._proc.pid if self._proc else None,
        )
        await self._send_request(req_id, "session/new", params)
        response = await self._wait_response(req_id, timeout=60.0)
        result = response.get("result", {})
        session_id = result.get("sessionId")
        log.info(
            "_create_session: response received: session_id=%s full_response=%r",
            session_id,
            response,
        )
        if not session_id:
            raise ACPSubprocessError(
                f"session/new did not return a sessionId: {response}"
            )
        self._sessions[session_id] = _SessionEntry(session_id=session_id)
        log.info("_create_session: created %s", session_id)
        return session_id

    async def _set_mode(self, session_id: str, mode_id: str) -> None:
        """Switch the agent mode on an existing session via session/set_mode.

        After session/new, kiro-cli defaults to kiro_default. This call
        switches to the desired agent (e.g. arth-test) so that the correct
        soul, steering, skills, and MCP tools are active.
        """
        self._assert_alive()
        req_id = self._alloc_id()
        log.info(
            "_set_mode: switching session %s to mode '%s'",
            session_id, mode_id,
        )
        await self._send_request(req_id, "session/set_mode", {
            "sessionId": session_id,
            "modeId": mode_id,
        })
        response = await self._wait_response(req_id, timeout=30.0)
        if "error" in response:
            log.error(
                "_set_mode: failed to set mode '%s' on session %s: %s",
                mode_id, session_id, response.get("error"),
            )
        else:
            log.info(
                "_set_mode: session %s now using mode '%s'",
                session_id, mode_id,
            )

    async def _try_load_session(self, session_id: str) -> bool:
        """Try to load a session on a running subprocess. Returns True on success.

        Per ACP spec, session/load triggers conversation replay via session/update
        notifications BEFORE the response arrives. We pre-register the session so
        those notifications get queued properly.
        """
        from pathlib import Path
        session_file = Path.home() / ".kiro" / "sessions" / "cli" / f"{session_id}.json"
        if not session_file.exists():
            return False
        # Pre-register so notifications arriving during load get queued
        self._sessions[session_id] = _SessionEntry(
            session_id=session_id,
            state=SessionState.IDLE,
        )
        try:
            req_id = self._alloc_id()
            await self._send_request(req_id, "session/load", {
                "sessionId": session_id,
                "cwd": self._cwd,
                "mcpServers": [],
                "_meta": {"_kiro.dev/session_file": str(session_file)},
            })
            response = await self._wait_response(req_id, timeout=60.0)
            if "error" in response:
                # Load failed — remove pre-registered entry
                del self._sessions[session_id]
                return False
            # Success — per ACP spec, response arrives after all history is replayed
            self._sessions[session_id].state = SessionState.ACTIVE
            log.info("_try_load_session: loaded %s", session_id)
            return True
        except (ACPSubprocessError, asyncio.TimeoutError):
            self._sessions.pop(session_id, None)
            return False

    def has_session(self, session_id: str) -> bool:
        """Check if a session is currently tracked in memory."""
        return session_id in self._sessions

    async def _drain_notifications(self, duration: float = 2.0) -> None:
        """Wait briefly to let MCP server init notifications flow through the reader."""
        await asyncio.sleep(duration)

    # ------------------------------------------------------------------
    # Internal — reader/writer loops
    # ------------------------------------------------------------------

    async def _writer_loop(self) -> None:
        """Drain the write queue and send messages to stdin."""
        assert self._proc and self._proc.stdin
        try:
            while True:
                data = await self._write_queue.get()
                self._proc.stdin.write(data)
                await self._proc.stdin.drain()
        except (asyncio.CancelledError, ConnectionResetError, BrokenPipeError):
            pass
        except Exception as exc:
            log.error("Writer loop error: %s", exc)

    async def _stderr_loop(self) -> None:
        """Read stderr from kiro-cli and log it for debugging."""
        assert self._proc and self._proc.stderr
        try:
            while True:
                line = await self._proc.stderr.readline()
                if not line:
                    break
                line_str = line.decode("utf-8", errors="replace").rstrip("\n")
                if line_str.strip():
                    log.warning("kiro-cli stderr: %s", line_str)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            log.debug("Stderr loop error: %s", exc)

    async def _reader_loop(self) -> None:
        """Read newline-delimited JSON-RPC messages from stdout and demux."""
        assert self._proc and self._proc.stdout
        try:
            while True:
                line = await self._proc.stdout.readline()
                if not line:
                    # EOF — subprocess exited
                    break
                line_str = line.decode("utf-8", errors="replace").rstrip("\n")
                if not line_str.strip():
                    continue
                try:
                    msg = json.loads(line_str)
                except json.JSONDecodeError:
                    log.debug("Non-JSON from kiro-cli: %s", line_str[:200])
                    continue

                self._dispatch_message(msg)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            log.error("Reader loop error: %s", exc)

        # If we reach here, the subprocess stdout closed (process exited)
        log.warning("kiro-cli subprocess stdout closed (exit code: %s)",
                    self._proc.returncode if self._proc else "?")
        self._handle_subprocess_death()

    def _dispatch_message(self, msg: dict) -> None:
        """Route an incoming JSON-RPC message to the right consumer."""
        # Case 1: Response to a request (has "id" and "result" or "error")
        msg_id = msg.get("id")
        if msg_id is not None and ("result" in msg or "error" in msg):
            # Check if this is a prompt response (end_turn)
            session_id = self._prompt_request_sessions.get(msg_id)
            if session_id is not None:
                # This is the final response for a prompt — deliver as end_turn
                result = msg.get("result", {})
                stop_reason = result.get("stopReason", "?")
                log.info("✅ [ACP] end_turn: session %s, stopReason=%s",
                         session_id[:8], stop_reason)
                entry = self._sessions.get(session_id)
                if entry:
                    event = ACPEvent(
                        kind="end_turn",
                        data=result,
                        session_id=session_id,
                    )
                    entry.event_queue.put_nowait(event)
                # Also resolve the pending future if anyone is waiting
                fut = self._pending_responses.pop(msg_id, None)
                if fut and not fut.done():
                    fut.set_result(msg)
            else:
                # Regular RPC response (initialize, session/new, session/load)
                fut = self._pending_responses.pop(msg_id, None)
                if fut and not fut.done():
                    fut.set_result(msg)
            return

        # Case 2: Notification (has "method" but no "id", or has "params")
        method = msg.get("method")
        if method == "session/update":
            self._dispatch_session_update(msg)
        elif method == "_kiro.dev/metadata":
            self._dispatch_metadata(msg)
        # Other notifications are ignored

    def _dispatch_session_update(self, msg: dict) -> None:
        """Route a session/update notification to the correct session queue."""
        params = msg.get("params") or {}
        session_id = params.get("sessionId")
        update = params.get("update") or {}
        session_update_kind = update.get("sessionUpdate", "unknown")

        # Debug logging for ACP events
        if session_update_kind == "tool_call":
            title = update.get("title", "?")
            tool_call_id = update.get("toolCallId", "?")
            # Field-name lottery: ACP standard is `rawInput`, but different
            # tools/clients have shipped variations over time. Try them all.
            tool_input = (
                update.get("rawInput")
                or update.get("input")
                or update.get("arguments")
                or update.get("params")
            )

            # Stash for correlation with the tool_call_update that follows.
            self._inflight_tool_calls[tool_call_id] = {
                "title": title,
                "input": tool_input,
                "started_at": time.monotonic(),
            }

            # One concise line carrying everything an operator needs at INFO.
            input_preview = ""
            if tool_input:
                try:
                    input_str = (
                        json.dumps(tool_input, ensure_ascii=False)
                        if not isinstance(tool_input, str)
                        else tool_input
                    )
                except (TypeError, ValueError):
                    input_str = repr(tool_input)
                input_preview = f" input={input_str[:300]}"
            else:
                # If we couldn't find the input under any known field, leave
                # a breadcrumb so the next debugging session knows where to
                # look — the full payload follows at DEBUG.
                input_preview = " input=<not extracted; see DEBUG payload>"

            log.info(
                "🔧 [ACP] tool_call START: %s (id=%s)%s",
                title, tool_call_id, input_preview,
            )

            # Always dump the full payload at DEBUG so we can audit field
            # names when the extraction misses something.
            try:
                full_payload = json.dumps(update, ensure_ascii=False, default=str)
            except (TypeError, ValueError):
                full_payload = repr(update)
            log.debug(
                "🔧 [ACP] tool_call full payload (id=%s): %s",
                tool_call_id, full_payload[:2000],
            )
        elif session_update_kind == "tool_call_update":
            self._log_tool_call_update(update)
        elif session_update_kind == "tool_call_chunk":
            title = update.get("title", "?")
            log.debug("🔧 [ACP] tool_call_chunk: %s", title)
        elif session_update_kind == "agent_message_chunk":
            content = update.get("content", {})
            text = content.get("text", "") if isinstance(content, dict) else str(content)
            # Log chunks that mention errors/issues at WARNING level for visibility
            error_keywords = ("error", "issue", "fail", "unable", "cannot", "couldn't", "authentication")
            if any(kw in text.lower() for kw in error_keywords):
                log.warning("💬 [ACP] agent mentions error: %s", text[:200])
            elif len(text) > 20:
                log.debug("💬 [ACP] agent_message_chunk: %s...", text[:50])

        if not session_id:
            # Try to find the session from active prompts
            # Some notifications may not carry sessionId at top level
            # Fall back to broadcasting to all active prompt sessions
            for sid, entry in self._sessions.items():
                if entry.state == SessionState.ACTIVE:
                    event = ACPEvent(
                        kind=session_update_kind,
                        data=update,
                        session_id=sid,
                    )
                    entry.event_queue.put_nowait(event)
            return

        entry = self._sessions.get(session_id)
        if entry is None:
            log.debug("session/update for unknown session %s", session_id)
            return

        event = ACPEvent(
            kind=session_update_kind,
            data=update,
            session_id=session_id,
        )
        entry.event_queue.put_nowait(event)

    # ----- Tool-call observability ------------------------------------------

    # Status values that indicate the tool call has finished, one way or
    # another. After a terminal status, the inflight entry can be released.
    _TERMINAL_STATUSES = frozenset({"completed", "failed", "canceled", "cancelled"})

    def _log_tool_call_update(self, update: dict) -> None:
        """Log a tool_call_update notification with full context.

        Correlates against the tool_call we saw earlier (by toolCallId) to
        emit a single line that includes title, duration, and — on failure —
        the original input and any error message kiro-cli or the tool body
        produced. Releases the inflight entry on terminal statuses to keep
        the tracking dict bounded.
        """
        status = update.get("status", "?")
        tool_call_id = update.get("toolCallId", "?")
        title_from_update = update.get("title")
        raw_output = update.get("rawOutput")
        explicit_error = update.get("error") or update.get("errorMessage")

        inflight = self._inflight_tool_calls.get(tool_call_id) or {}
        title = title_from_update or inflight.get("title") or "?"
        # kiro-cli echoes rawInput on the update frame too. Prefer the
        # inflight copy (captured at start) but fall back to the update so
        # we still have input on lines we missed an inflight entry for.
        original_input = (
            inflight.get("input")
            or update.get("rawInput")
            or update.get("input")
            or update.get("arguments")
        )
        started_at = inflight.get("started_at")
        duration_ms = (
            int((time.monotonic() - started_at) * 1000) if started_at else None
        )

        # Pull a short error message out of common places — different tools
        # report errors differently and we want one line to look at.
        tool_error_msg: str | None = None
        result_summary: str | None = None
        content_text: str | None = None

        if raw_output:
            try:
                parsed = (
                    json.loads(raw_output) if isinstance(raw_output, str) else raw_output
                )
            except (json.JSONDecodeError, TypeError):
                parsed = None
            if isinstance(parsed, dict):
                # Our MCP tool error envelope
                tool_error_msg = (
                    parsed.get("error_message")
                    or parsed.get("errorMessage")
                    or (parsed.get("message") if parsed.get("error") else None)
                )
                summary = parsed.get("agent_summary")
                if isinstance(summary, str):
                    result_summary = summary[:120]
                # kiro-cli's web_fetch / web_search style: a list of "items"
                # each with text/json content. The first text item is often
                # the error description on failure.
                items = parsed.get("items") or parsed.get("content")
                if isinstance(items, list) and items:
                    content_text = self._extract_first_text(items)
            # Always keep the rawOutput at DEBUG for post-mortem.
            try:
                raw_str = (
                    raw_output if isinstance(raw_output, str)
                    else json.dumps(raw_output, ensure_ascii=False, default=str)
                )
            except (TypeError, ValueError):
                raw_str = repr(raw_output)
            log.debug(
                "🔧 [ACP] tool_call rawOutput: %s (id=%s) status=%s → %s",
                title, tool_call_id, status, raw_str[:1500],
            )

        # The update itself sometimes carries a content array (kiro-cli's
        # web_fetch failure path puts the URL-not-trusted message here).
        if not content_text:
            update_content = update.get("content")
            if isinstance(update_content, list):
                content_text = self._extract_first_text(update_content)
            elif isinstance(update_content, dict):
                content_text = self._extract_first_text([update_content])

        # Render the original input compactly so it can ride on the same
        # log line as the failure — no more grepping by id across rows.
        input_preview = ""
        if original_input is not None:
            try:
                input_str = (
                    json.dumps(original_input, ensure_ascii=False)
                    if not isinstance(original_input, str)
                    else original_input
                )
            except (TypeError, ValueError):
                input_str = repr(original_input)
            input_preview = f" input={input_str[:300]}"

        duration_part = f" duration={duration_ms}ms" if duration_ms is not None else ""

        if status in ("failed", "canceled", "cancelled"):
            # Promote to WARNING so it surfaces in journalctl filters.
            #
            # Empirical note: kiro-cli's web_fetch failure path sends a
            # tool_call_update with status=failed and NO rawOutput / error /
            # errorMessage / content. The reason (e.g. URL not in trusted
            # list) is delivered later as agent_message_chunk text, not on
            # the update itself. Synthesize a useful hint when nothing else
            # is available so operators don't have to read the agent's
            # subsequent prose to know what happened.
            err = (
                tool_error_msg
                or content_text
                or explicit_error
            )
            if not err and title in ("Fetching web content", "web_fetch"):
                # kiro-cli's web_fetch failure path sends a tool_call_update
                # with status=failed and no error string. Common causes when
                # the agent runs with --trust-all-tools (so the trusted-domain
                # check is bypassed): upstream HTTP error / Cloudflare or bot
                # protection / kiro-cli's internal fetch timeout (~3s).
                # The exact reason is sometimes in the agent's next message
                # chunk; the FAILED full update line below has everything
                # kiro-cli sent us.
                err = "(no error from kiro-cli; likely upstream HTTP error, bot protection, or fetch timeout)"
            err = err or "(no error message provided by kiro-cli)"

            log.warning(
                "🔧 [ACP] tool_call FAILED: %s (id=%s) status=%s%s%s → %s",
                title, tool_call_id, status, duration_part, input_preview,
                str(err)[:400],
            )
            # On failure, always dump the whole update payload at WARNING.
            # If we still can't tell what went wrong from the line above,
            # this gives the operator everything kiro-cli sent us.
            try:
                full_update = json.dumps(update, ensure_ascii=False, default=str)
            except (TypeError, ValueError):
                full_update = repr(update)
            log.warning(
                "🔧 [ACP] tool_call FAILED full update (id=%s): %s",
                tool_call_id, full_update[:2000],
            )
        elif status == "completed":
            # Tool body returned its own error envelope despite a "completed"
            # transport-level status — that's still worth a WARN.
            if tool_error_msg:
                log.warning(
                    "🔧 [ACP] tool_call returned error: %s (id=%s)%s%s → %s",
                    title, tool_call_id, duration_part, input_preview,
                    str(tool_error_msg)[:300],
                )
            else:
                tail = f" → {result_summary}" if result_summary else ""
                log.info(
                    "🔧 [ACP] tool_call OK: %s (id=%s)%s%s",
                    title, tool_call_id, duration_part, tail,
                )
        else:
            # Non-terminal status (e.g. "running" with progress). Leave at INFO.
            log.info(
                "🔧 [ACP] tool_call status=%s id=%s title=%s",
                status, tool_call_id, title,
            )

        # Release the inflight entry on terminal status. Do this last so any
        # logging above can still reference the original input.
        if status in self._TERMINAL_STATUSES:
            self._inflight_tool_calls.pop(tool_call_id, None)

    @staticmethod
    def _extract_first_text(items: list) -> str | None:
        """Best-effort grab of the first human-readable text from a content
        list. Handles ACP-shaped variants like ``[{"Text": "..."}]``,
        ``[{"text": "..."}]``, and ``[{"type": "text", "text": "..."}]``."""
        for item in items:
            if not isinstance(item, dict):
                continue
            text = item.get("Text") or item.get("text")
            if isinstance(text, str) and text:
                return text[:300]
            # Sometimes content nests another list (e.g. items[].content[])
            nested = item.get("content")
            if isinstance(nested, list):
                inner = ACPManager._extract_first_text(nested)
                if inner:
                    return inner
        return None

    def _dispatch_metadata(self, msg: dict) -> None:
        """Route _kiro.dev/metadata to the active prompt session."""
        params = msg.get("params") or {}
        session_id = params.get("sessionId")

        # Log turn cost and duration
        metering = params.get("meteringUsage", [])
        duration_ms = params.get("turnDurationMs")
        if metering or duration_ms:
            credits = sum(u.get("credits", 0) for u in metering if isinstance(u, dict))
            log.info("📊 [ACP] turn complete: %.3f credits, %dms",
                     credits, duration_ms or 0)

        # Metadata may not carry sessionId — deliver to all active sessions
        targets: list[_SessionEntry] = []
        if session_id:
            entry = self._sessions.get(session_id)
            if entry:
                targets.append(entry)
        else:
            targets = [
                e for e in self._sessions.values()
                if e.state == SessionState.ACTIVE
            ]

        for entry in targets:
            event = ACPEvent(
                kind="metadata",
                data=params,
                session_id=entry.session_id,
            )
            entry.event_queue.put_nowait(event)

    def _handle_subprocess_death(self) -> None:
        """Mark all sessions as needing reload and fail in-flight requests."""
        self._started = False

        # Mark all sessions as needing reload
        for entry in self._sessions.values():
            entry.state = SessionState.NEEDS_RELOAD
            # Send None sentinel to unblock any waiting prompt() callers
            entry.event_queue.put_nowait(None)

        # Fail all pending RPC responses
        exc = ACPSubprocessError("kiro-cli subprocess exited unexpectedly")
        for fut in self._pending_responses.values():
            if not fut.done():
                fut.set_exception(exc)
        self._pending_responses.clear()
        self._prompt_request_sessions.clear()

        log.error("kiro-cli subprocess died; all sessions marked for reload")

    # ------------------------------------------------------------------
    # Internal — JSON-RPC helpers
    # ------------------------------------------------------------------

    def _alloc_id(self) -> int:
        """Allocate the next JSON-RPC request id."""
        rid = self._next_id
        self._next_id += 1
        return rid

    async def _send_request(
        self, req_id: int, method: str, params: dict
    ) -> None:
        """Enqueue a JSON-RPC request for sending."""
        msg = {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": method,
            "params": params,
        }
        data = (json.dumps(msg) + "\n").encode("utf-8")
        await self._write_queue.put(data)

    async def _wait_response(self, req_id: int, timeout: float = 30.0) -> dict:
        """Wait for a JSON-RPC response with the given id.

        Raises:
            ACPSubprocessError: If the subprocess dies before responding.
            asyncio.TimeoutError: If no response arrives within timeout.
        """
        fut: asyncio.Future[dict] = asyncio.get_event_loop().create_future()
        self._pending_responses[req_id] = fut

        try:
            return await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError:
            self._pending_responses.pop(req_id, None)
            raise ACPSubprocessError(
                f"Timeout waiting for response to request {req_id}"
            )

    def _assert_alive(self) -> None:
        """Raise if the subprocess is not running."""
        if not self._started or self._proc is None or self._proc.returncode is not None:
            raise ACPNotStartedError(
                "ACPManager subprocess is not running. Call ensure_started() first."
            )
