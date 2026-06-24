"""Per-request agent selection in chat.py (P4) — registry + allowlist.

Pure unit tests: no ACP subprocess. Verifies the Tax tab can route to arth-tax
while the dashboard stays on the default, and that unknown agents fall back.
"""

import finagent.api.chat as chat


def test_resolve_agent_allowlist():
    assert chat._resolve_agent(None) == chat._DEFAULT_AGENT
    assert chat._resolve_agent("arth") == "arth"
    assert chat._resolve_agent("arth-tax") == "arth-tax"
    assert chat._resolve_agent("not-an-agent") == chat._DEFAULT_AGENT  # safe fallback


def test_manager_registry_keyed_by_agent(monkeypatch):
    created = []

    class FakeMgr:
        def __init__(self, agent_name=None):
            self.agent_name = agent_name
            created.append(agent_name)

    monkeypatch.setattr("finagent.kiro.acp_manager.ACPManager", FakeMgr)
    chat._acp_managers.clear()

    m_arth = chat._get_acp_manager("arth")
    m_tax = chat._get_acp_manager("arth-tax")
    m_arth_again = chat._get_acp_manager("arth")  # cached, no new subprocess

    assert m_arth is m_arth_again          # one manager per agent (cached)
    assert m_arth is not m_tax             # distinct subprocess per agent
    assert m_tax.agent_name == "arth-tax"
    assert created == ["arth", "arth-tax"]  # FakeMgr built once per agent


def test_unknown_agent_routes_to_default(monkeypatch):
    class FakeMgr:
        def __init__(self, agent_name=None):
            self.agent_name = agent_name

    monkeypatch.setattr("finagent.kiro.acp_manager.ACPManager", FakeMgr)
    chat._acp_managers.clear()
    mgr = chat._get_acp_manager("evil-agent")
    assert mgr.agent_name == chat._DEFAULT_AGENT
