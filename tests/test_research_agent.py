"""Mocked tests for the Groq + Tavily Research Agent (no real API keys needed)."""
import json
import sqlite3
from types import SimpleNamespace

import groq
import httpx
import pytest
import requests
import tavily

from backend import agents, config, database
from backend.research_agent import ResearchAgent, build_search_query, should_search_web


def _fake_groq_completion(content: str):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


class _FakeGroqClient:
    def __init__(self, handler):
        self._handler = handler
        self.calls = []
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create)
        )

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        return self._handler(**kwargs)


class _FakeTavilyClient:
    def __init__(self, handler):
        self._handler = handler
        self.calls = []

    def search(self, **kwargs):
        self.calls.append(kwargs)
        return self._handler(**kwargs)


def test_research_status_endpoint(client, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    r = client.get("/agents/research/status")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "unconfigured"
    assert body["groq_configured"] is False
    assert body["tavily_configured"] is False

    # Placeholder keys must still count as unconfigured.
    monkeypatch.setenv("GROQ_API_KEY", "your-groq-api-key-here")
    monkeypatch.setenv("TAVILY_API_KEY", "your-tavily-api-key-here")
    assert client.get("/agents/research/status").json()["status"] == "unconfigured"

    # Groq only -> llm_only.
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_key_123")
    body = client.get("/agents/research/status").json()
    assert body["status"] == "llm_only"
    assert body["groq_configured"] is True
    assert "gsk_test_key_123" not in json.dumps(body)

    # Both configured -> ready.
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test-key-456")
    body = client.get("/agents/research/status").json()
    assert body["status"] == "ready"
    assert body["tavily_configured"] is True
    assert "tvly-test-key-456" not in json.dumps(body)


def test_should_search_web_and_query_builder():
    assert should_search_web("Research recent trends in renewable energy") is True
    assert should_search_web("Find background articles about the EU AI Act") is True
    assert should_search_web("Explain the conceptual difference between BFS and DFS") is False
    assert build_search_query("Research recent trends in renewable energy") == "recent trends in renewable energy"


def test_research_task_with_mocked_tavily_and_groq(client, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_mock_key")
    monkeypatch.setenv("TAVILY_API_KEY", "tvly_mock_key")

    fake_tavily = _FakeTavilyClient(
        lambda **kw: {
            "results": [
                {
                    "title": "Quantum Computing Trends 2026",
                    "url": "https://example.com/quantum-2026",
                    "content": "Error correction milestones accelerated in 2026.",
                },
                {
                    "title": "Duplicate Quantum URL",
                    "url": "https://example.com/quantum-2026",
                    "content": "Duplicate entry should be deduplicated.",
                },
                {
                    "title": "Fault-Tolerant Qubits Overview",
                    "url": "https://example.org/qubits",
                    "content": "Logical qubit demonstrations improved stability.",
                },
            ]
        }
    )
    llm_payload = json.dumps(
        {
            "summary": "Quantum computing in 2026 focuses on error correction [1] and logical qubits [2].",
            "key_findings": [
                "Error correction milestones accelerated [1].",
                "Logical qubit stability improved across labs [2].",
            ],
            "analysis": "Web sources [1] and [2] show steady progress toward fault-tolerant hardware.",
        }
    )
    fake_groq = _FakeGroqClient(lambda **kw: _fake_groq_completion(llm_payload))

    agent = agents.get_agent("Research Agent")
    monkeypatch.setattr(agent, "_create_tavily_client", lambda api_key: fake_tavily)
    monkeypatch.setattr(agent, "_create_groq_client", lambda api_key, timeout, max_retries: fake_groq)

    r = client.post(
        "/tasks",
        json={"description": "Research recent trends and gather sources about quantum computing"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "completed"
    assert body["selected_agent"] == "Research Agent"
    assert body["rebalanced"] is False
    assert len(fake_tavily.calls) == 1
    assert len(fake_groq.calls) == 1
    assert len(body["sources"]) == 2
    assert body["sources"][0]["title"] == "Quantum Computing Trends 2026"
    assert body["sources"][0]["url"] == "https://example.com/quantum-2026"
    assert body["research_details"]["used_web_search"] is True
    assert body["research_details"]["search_status"] == "success"
    assert body["research_details"]["mode"] == "live"
    assert "Quantum Computing Trends 2026" in body["result"]
    assert "https://example.com/quantum-2026" in body["result"]

    stored = client.get(f"/tasks/{body['task_id']}").json()
    assert len(stored["sources"]) == 2
    assert stored["research_details"]["mode"] == "live"


def test_conceptual_research_task_skips_tavily(client, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_mock_key")
    monkeypatch.setenv("TAVILY_API_KEY", "tvly_mock_key")

    tavily_called = False

    def fail_if_called(api_key):
        nonlocal tavily_called
        tavily_called = True
        return _FakeTavilyClient(lambda **kw: {"results": []})

    fake_groq = _FakeGroqClient(
        lambda **kw: _fake_groq_completion(
            json.dumps(
                {
                    "summary": "BFS explores level by level while DFS explores depth-first.",
                    "key_findings": ["BFS uses a queue.", "DFS uses a stack or recursion."],
                    "analysis": "Choose BFS for shortest unweighted paths and DFS for topological traversal.",
                }
            )
        )
    )

    agent = agents.get_agent("Research Agent")
    monkeypatch.setattr(agent, "_create_tavily_client", fail_if_called)
    monkeypatch.setattr(agent, "_create_groq_client", lambda api_key, timeout, max_retries: fake_groq)

    r = client.post(
        "/tasks",
        json={"description": "Explore and summarize the conceptual difference between BFS and DFS"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "completed"
    assert body["selected_agent"] == "Research Agent"
    assert tavily_called is False
    assert body["sources"] == []
    assert body["research_details"]["used_web_search"] is False
    assert body["research_details"]["search_status"] == "skipped"
    assert body["research_details"]["mode"] == "llm_only"


def test_empty_tavily_results_handled_gracefully(client, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_mock_key")
    monkeypatch.setenv("TAVILY_API_KEY", "tvly_mock_key")

    fake_tavily = _FakeTavilyClient(lambda **kw: {"results": []})
    fake_groq = _FakeGroqClient(
        lambda **kw: _fake_groq_completion(
            json.dumps(
                {
                    "summary": "Answered from general knowledge because no search results were returned.",
                    "key_findings": ["No live web hits were returned."],
                    "analysis": "Provided baseline synthesis without external citations.",
                }
            )
        )
    )

    agent = agents.get_agent("Research Agent")
    monkeypatch.setattr(agent, "_create_tavily_client", lambda api_key: fake_tavily)
    monkeypatch.setattr(agent, "_create_groq_client", lambda api_key, timeout, max_retries: fake_groq)

    r = client.post("/tasks", json={"description": "Find recent articles about obscure topic xyz"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "completed"
    assert body["sources"] == []
    assert body["research_details"]["search_status"] == "empty"
    assert body["research_details"]["mode"] == "llm_only"


@pytest.mark.parametrize(
    "exc_factory, expected_status",
    [
        (lambda: requests.Timeout("timed out"), "timeout"),
        (lambda: tavily.InvalidAPIKeyError("invalid key tvly-secret999"), "error"),
    ],
)
def test_tavily_errors_fall_back_to_llm_without_leaking_secrets(client, monkeypatch, exc_factory, expected_status):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_mock_key")
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-secret999")

    def raise_tavily(**kw):
        raise exc_factory()

    fake_tavily = _FakeTavilyClient(raise_tavily)
    fake_groq = _FakeGroqClient(
        lambda **kw: _fake_groq_completion(
            json.dumps(
                {
                    "summary": "Completed reasoning despite web search failure.",
                    "key_findings": ["Fallback synthesis succeeded."],
                    "analysis": "Groq generated an answer without live web sources.",
                }
            )
        )
    )

    agent = agents.get_agent("Research Agent")
    monkeypatch.setattr(agent, "_create_tavily_client", lambda api_key: fake_tavily)
    monkeypatch.setattr(agent, "_create_groq_client", lambda api_key, timeout, max_retries: fake_groq)

    r = client.post("/tasks", json={"description": "Research latest renewable energy market updates"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "completed"
    assert body["research_details"]["search_status"] == expected_status
    assert "tvly-secret999" not in json.dumps(body)
    assert "tvly-secret999" not in json.dumps(client.get("/logs").json())


def test_groq_timeout_and_error_preserve_sources_and_redact_secrets(client, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_super_secret_key")
    monkeypatch.setenv("TAVILY_API_KEY", "tvly_mock_key")

    fake_tavily = _FakeTavilyClient(
        lambda **kw: {
            "results": [
                {
                    "title": "EU AI Act Overview",
                    "url": "https://example.eu/ai-act",
                    "content": "Summary of the regulation.",
                }
            ]
        }
    )

    def raise_groq(**kw):
        req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
        resp = httpx.Response(401, request=req)
        raise groq.AuthenticationError(
            "Invalid key gsk_super_secret_key",
            response=resp,
            body={"error": {"message": "Invalid key gsk_super_secret_key"}},
        )

    fake_groq = _FakeGroqClient(raise_groq)

    agent = agents.get_agent("Research Agent")
    monkeypatch.setattr(agent, "_create_tavily_client", lambda api_key: fake_tavily)
    monkeypatch.setattr(agent, "_create_groq_client", lambda api_key, timeout, max_retries: fake_groq)

    r = client.post("/tasks", json={"description": "Find background articles about the EU AI Act"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "failed"
    assert "authentication failed" in body["result"].lower()
    assert len(body["sources"]) == 1
    assert body["sources"][0]["url"] == "https://example.eu/ai-act"
    assert "gsk_super_secret_key" not in json.dumps(body)
    assert "gsk_super_secret_key" not in json.dumps(client.get("/logs").json())

    # Also test APITimeoutError handling.
    def raise_timeout(**kw):
        req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
        raise groq.APITimeoutError(request=req)

    monkeypatch.setattr(
        agent,
        "_create_groq_client",
        lambda api_key, timeout, max_retries: _FakeGroqClient(raise_timeout),
    )
    r2 = client.post("/tasks", json={"description": "Research recent EU AI Act timelines"})
    assert r2.status_code == 200
    assert r2.json()["status"] == "failed"
    assert "timed out" in r2.json()["result"].lower()


def test_missing_groq_key_with_tavily_returns_degraded_sources(client, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("TAVILY_API_KEY", "tvly_mock_key")

    fake_tavily = _FakeTavilyClient(
        lambda **kw: {
            "results": [
                {
                    "title": "Cloud Computing History",
                    "url": "https://example.com/cloud-history",
                    "content": "From mainframes to serverless.",
                }
            ]
        }
    )

    agent = agents.get_agent("Research Agent")
    monkeypatch.setattr(agent, "_create_tavily_client", lambda api_key: fake_tavily)

    r = client.post("/tasks", json={"description": "Gather sources about the history of cloud computing"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "completed"
    assert body["research_details"]["mode"] == "degraded"
    assert len(body["sources"]) == 1
    assert "https://example.com/cloud-history" in body["result"]


def test_non_json_groq_response_wraps_cleanly(client, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_mock_key")
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)

    fake_groq = _FakeGroqClient(
        lambda **kw: _fake_groq_completion("Plain text research answer line 1.\nMore detailed insight.")
    )
    agent = agents.get_agent("Research Agent")
    monkeypatch.setattr(agent, "_create_groq_client", lambda api_key, timeout, max_retries: fake_groq)

    r = client.post("/tasks", json={"description": "Summarize distributed consensus concepts"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "completed"
    assert "Plain text research answer line 1." in body["result"]
    assert body["research_details"]["analysis"].startswith("Plain text research answer")


def test_rebalanced_security_task_executes_with_research_agent(client, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_mock_key")
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)

    fake_groq = _FakeGroqClient(
        lambda **kw: _fake_groq_completion(
            json.dumps(
                {
                    "summary": "Reviewed login security concepts under rebalanced execution.",
                    "key_findings": ["Check MFA enforcement.", "Check rate limiting."],
                    "analysis": "Rebalanced security task analyzed by Research Agent.",
                }
            )
        )
    )
    agent = agents.get_agent("Research Agent")
    monkeypatch.setattr(agent, "_create_groq_client", lambda api_key, timeout, max_retries: fake_groq)

    client.patch("/agents/Security Agent/availability", json={"available": False})
    client.patch("/agents/Analysis Agent/availability", json={"available": False})

    r = client.post("/tasks", json={"description": "Scan the login service for security vulnerabilities"})
    assert r.status_code == 200
    body = r.json()
    assert body["selected_agent"] == "Research Agent"
    assert body["rebalanced"] is True
    assert body["status"] == "completed"


def test_sqlite_migration_preserves_legacy_rows(tmp_path, monkeypatch):
    legacy_db = tmp_path / "legacy.db"
    conn = sqlite3.connect(legacy_db)
    conn.executescript(
        """
        CREATE TABLE agents (
            name TEXT PRIMARY KEY,
            available INTEGER NOT NULL DEFAULT 1,
            max_concurrent INTEGER NOT NULL DEFAULT 3
        );
        CREATE TABLE tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            description TEXT NOT NULL,
            task_category TEXT,
            selected_agent TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            scheduler_score REAL,
            reason TEXT,
            result TEXT,
            duration_seconds REAL,
            created_at TEXT NOT NULL,
            started_at TEXT,
            completed_at TEXT
        );
        CREATE TABLE execution_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER,
            level TEXT NOT NULL,
            event TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        INSERT INTO tasks (description, task_category, selected_agent, status, result, duration_seconds, created_at)
        VALUES ('Legacy simulated task', 'Security Agent', 'Security Agent', 'completed', 'Legacy result', 1.2, '2026-01-01T00:00:00+00:00');
        """
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(config, "DB_PATH", str(legacy_db))
    database.init_db()

    legacy_row = database.get_task(1)
    assert legacy_row["description"] == "Legacy simulated task"
    assert legacy_row["result"] == "Legacy result"
    assert legacy_row["sources"] == []
    assert legacy_row["research_details"] is None

    new_id = database.create_task("Research new task", "Research Agent")
    database.complete_task(
        new_id,
        "completed",
        "New result",
        0.5,
        sources=[{"title": "Example", "url": "https://example.com", "snippet": "Snippet"}],
        research_details={"mode": "live", "source_count": 1},
    )
    new_row = database.get_task(new_id)
    assert new_row["sources"][0]["url"] == "https://example.com"
    assert new_row["research_details"]["mode"] == "live"
