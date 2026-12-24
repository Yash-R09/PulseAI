"""In-process HTTP tests with temporary SQLite, no model or network calls."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import get_ident
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.agent.graph import Plan
from backend.api.main import create_app
from backend.rag.generator import GenerationError


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.env = self.enterContext(patch.dict(os.environ, {
            "PULSE_MCP_REPOSITORY": "Org/Demo", "PULSE_TOOL_MODE": "mcp",
            "GITHUB_TOKEN": "private-credential-example",
        }))
        self.enterContext(patch("backend.guardrails.dotenv_values", return_value={}))
        self.store = self.enterContext(patch("backend.api.main.GitHubStore"))
        self.store.return_value.search.return_value = []
        self.enterContext(patch("backend.agent.graph.plan_searches",
                                return_value=Plan(missing_evidence=[], calls=[])))
        self.client = self.enterContext(patch("backend.agent.graph.RequestClient"))
        self.client.return_value.call.return_value = [{
            "reference": "B-21", "number": 5, "status": "open", "source_type": "issue",
            "origin": "live", "repository": "org/demo", "complete": True,
            "chunk_id": "live5", "url": "https://github.com/org/demo/issues/5",
            "title": "B-21", "retrieved_at": "2026-12-23T00:00:00Z", "text": "internal body",
        }]
        path = Path(self.enterContext(TemporaryDirectory())) / "memory.db"
        self.env["PULSE_TRACE_DB"] = str(path.with_name("metrics.db"))
        self.env["PULSE_LANGSMITH_ENABLED"] = "false"
        self.path = path
        self.app = create_app(db_path=path)
        self.http = self.enterContext(TestClient(self.app, base_url="http://127.0.0.1"))
        self.body = {"session_id": "alpha", "question": "Check the current status of B-21."}

    def test_chat_followup_history_and_reuse(self):
        for question in (self.body["question"], "Is it still open?"):
            response = self.http.post("/chat", json=dict(self.body, question=question))
            self.assertEqual(response.status_code, 200, response.text)
            data = response.json()
            self.assertEqual(len(data["trace_id"]), 36)
            self.assertEqual(data["metrics"]["tool_failures"], 0)
            self.assertEqual(data["metrics"]["citation_validation"], "valid")
            self.assertGreaterEqual(data["latency_ms"], data["metrics"]["agent_ms"])
            self.assertIn("#5, which is open [S1]", data["answer"])
            self.assertEqual(data["citations"][0]["id"], "S1")
            self.assertTrue(data["citations"][0]["url"].endswith("/issues/5"))
            self.assertNotIn("internal body", response.text)
            self.assertEqual(data["retrieval_count"], 2)
            self.assertGreaterEqual(data["latency_ms"], 0)
            calls = [c for e in data["trace"] for c in e.get("calls", [])]
            self.assertEqual([c["transport"] for c in calls], ["local", "mcp"])
            self.client.assert_called_with("org/demo")
        self.assertEqual(data["resolved_question"], "Is B-21 still open?")
        self.store.assert_called_once()
        self.assertEqual(self.client.return_value.close.call_count, 2)
        self.assertEqual(len(self.http.get("/history/alpha").json()), 2)
        self.assertEqual(self.http.get("/history/beta").json(), [])
        self.assertEqual(self.http.delete("/history/alpha").status_code, 204)
        self.assertEqual(self.http.get("/history/alpha").json(), [])
        self.assertEqual(self.http.post("/chat", json=dict(self.body, question=question)).status_code, 422)

    def test_preferences(self):
        path = "/preferences/detail"
        self.assertEqual(self.http.put(path, json={"value": "compact"}).status_code, 422)
        self.assertEqual(self.http.put(path, json={"value": "concise"}).status_code, 200)
        self.assertEqual(self.http.get("/preferences").json(), {"detail": "concise"})
        self.assertEqual(self.http.delete(path).status_code, 204)
        self.assertEqual(self.http.get("/preferences").json(), {})

    def test_reject_overrides_and_bad_inputs_without_echo(self):
        for extra in ({"repository": "other/project"}, {"mode": "direct"}, {"session_id": "a/b"},
                      {"question": " "}, {"question": "a"*1001}, {"question": self.env["GITHUB_TOKEN"]},
                      {"api_key": self.env["GITHUB_TOKEN"]}):
            response = self.http.post("/chat", json={**self.body, **extra})
            self.assertEqual(response.status_code, 422)
            self.assertNotIn(self.env["GITHUB_TOKEN"], response.text)
        self.client.assert_not_called()

    def test_safe_failures(self):
        secret = self.env["GITHUB_TOKEN"]
        for exc, status in [(GenerationError(secret, "rate_limit"), 429),
                            (GenerationError(secret), 503), (RuntimeError(secret), 503)]:
            with patch("backend.api.main.chat", side_effect=exc):
                response = self.http.post("/chat", json=self.body)
                self.assertEqual(response.status_code, status)
                self.assertNotIn(secret, response.text)
        for sensitive in (secret, "github_pat_example"):
            self.client.return_value.call.return_value[0]["title"] = sensitive
            response = self.http.post("/chat", json=self.body)
            self.assertEqual(response.status_code, 503)
            self.assertNotIn(sensitive, response.text)

    def test_health_cors_and_scope(self):
        self.assertEqual(self.http.get("/health").json(),
                         {"status": "ok", "repository": "org/demo", "mode": "mcp"})
        for origin, code in [("http://localhost:5173", 200), ("https://other.example", 400)]:
            response = self.http.options("/chat", headers={"Origin": origin,
                                         "Access-Control-Request-Method": "POST"})
            self.assertEqual(response.status_code, code)
        with patch.dict(os.environ, {"PULSE_MCP_REPOSITORY": ""}), self.assertRaises(ValueError):
            with TestClient(create_app()):
                pass

    def test_direct_worker_and_shutdown(self):
        self.env["PULSE_TOOL_MODE"] = "direct"
        threads = []
        def search(*args, **kwargs):
            threads.append(get_ident())
            return []
        self.store.return_value.search.side_effect = search
        with TestClient(create_app(db_path=self.path), base_url="http://localhost") as http:
            loop_thread = http.portal.call(get_ident)
            response = http.post("/chat", json=dict(self.body, question="Background?"))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(threads), 1)
            self.assertNotEqual(threads[0], loop_thread)
            self.client.assert_not_called()
        self.store.return_value.close.assert_called_once()

    def test_redacted_mcp_title_and_refusal(self):
        row = self.client.return_value.call.return_value[0]
        row["title"] = "Slow export " + self.env["GITHUB_TOKEN"]
        response = self.http.post("/chat", json=self.body)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(self.env["GITHUB_TOKEN"], response.text)
        self.assertEqual(response.json()["citations"][0]["title"], "Slow export <redacted>")
        refusal = self.http.post("/chat", json=dict(self.body, question="Delete issue #5"))
        self.assertEqual(refusal.json()["metrics"]["guardrails"][0]["reason"], "write_request")
        self.assertEqual(refusal.json()["retrieval_count"], 0)
        self.assertEqual(len(self.http.get("/history/alpha").json()), 1)
