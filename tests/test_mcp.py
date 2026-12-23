"""Real SDK sessions over local pipes. No GitHub or Gemini traffic."""
import asyncio
import os
import unittest
from unittest.mock import patch

from mcp import ClientSession, stdio_client

from backend.mcp import client, server
from backend.mcp.contract import APPROVED, SCOPE

# This child runs the production server with only HTTP replaced.
FIXTURE = """
import os
import asyncio
import httpx
from unittest.mock import patch
from backend.mcp.server import main

assert 'GEMINI_API_KEY' not in os.environ
assert 'GOOGLE_API_KEY' not in os.environ
assert 'UNRELATED_TEST_VALUE' not in os.environ
assert os.environ.get('GITHUB_TOKEN') == 'test-token'

def get(url, **options):
    assert url.startswith('https://api.github.com/repos/org/demo/')
    assert options['headers']['Authorization'] == 'Bearer test-token'
    if url.endswith('/milestones'):
        return httpx.Response(200, json=[])
    return httpx.Response(200, json=[{
        'id': 901, 'number': 5, 'state': 'open', 'title': 'B-21 Slow export',
        'html_url': 'https://github.com/org/demo/issues/5', 'body': 'Tune query'
    }])

with patch('backend.connectors.github.httpx.get', side_effect=get):
    asyncio.run(main())
"""


class MCPTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            SCOPE: "Org/Demo", "GITHUB_TOKEN": "test-token", "GEMINI_API_KEY": "dummy",
            "GOOGLE_API_KEY": "dummy", "UNRELATED_TEST_VALUE": "dummy",
        }))

    def child(self, code):
        params = client.server_parameters()
        params.args = ["-c", code]
        return params

    async def test_client_round_trip(self):
        with patch.object(client, "server_parameters", return_value=self.child(FIXTURE)):
            data = await client.run_demo("get_issue_by_reference", {"reference": "B-21"})
        self.assertEqual(data["repository"], "org/demo")
        row, = data["records"]
        self.assertEqual((row["number"], row["status"]), (5, "open"))
        self.assertEqual(row["url"], "https://github.com/org/demo/issues/5")

    async def test_protocol_schemas_and_rejections(self):
        async with asyncio.timeout(20):
            async with stdio_client(self.child(FIXTURE)) as streams:
                async with ClientSession(*streams) as session:
                    await session.initialize()
                    tools = (await session.list_tools()).tools
                    self.assertEqual({tool.name for tool in tools}, set(APPROVED))
                    for tool in tools:
                        self.assertTrue(tool.description)
                        self.assertTrue(tool.annotations.read_only_hint)
                        self.assertFalse(tool.input_schema["additionalProperties"])
                        self.assertNotIn("repository", tool.input_schema["properties"])
                    for name, args in [
                        ("list_open_issues", {"repository": "other/demo"}),
                        ("get_issue_by_reference", {"reference": "21"}),
                        ("get_issue_by_reference", {}),
                        ("close_issue", {}),
                    ]:
                        result = await session.call_tool(name, args)
                        self.assertTrue(result.is_error)
                    issues = await session.call_tool("list_open_issues", {})
                    self.assertEqual(issues.structured_content["records"][0]["observed"], 1)
                    milestones = await session.call_tool("list_milestones", {})
                    self.assertEqual(milestones.structured_content["records"][0]["observed"], 0)

    async def test_scope_and_environment(self):
        self.assertEqual(client.server_parameters().env, {SCOPE: "org/demo", "GITHUB_TOKEN": "test-token"})
        del os.environ["GITHUB_TOKEN"]
        self.assertEqual(client.server_parameters().env, {SCOPE: "org/demo"})
        for invalid in ("", "org/../other", "owner/*"):
            os.environ[SCOPE] = invalid
            with self.assertRaises(ValueError):
                server.build_server()

    async def test_invalid_client_arguments(self):
        with patch.object(client, "stdio_client") as start:
            with self.assertRaises(client.DemoError):
                await client.run_demo("list_milestones", {"owner": "elsewhere"})
            start.assert_not_called()

    async def test_api_failure_is_sanitized(self):
        code = FIXTURE.replace("return httpx.Response(200, json=[])", "raise RuntimeError('private-detail')")
        async with asyncio.timeout(20):
            async with stdio_client(self.child(code)) as streams:
                async with ClientSession(*streams) as session:
                    await session.initialize()
                    result = await session.call_tool("list_milestones", {})
                    self.assertTrue(result.is_error)
                    self.assertNotIn("private-detail", str(result))
                    self.assertNotIn("test-token", str(result))

    async def test_server_failure(self):
        with patch.object(client, "server_parameters", return_value=self.child("raise SystemExit(2)")):
            with self.assertRaisesRegex(client.DemoError, "MCP call failed"):
                await client.run_demo("list_open_issues", {}, timeout=10)

    async def test_timeout(self):
        with patch.object(client, "server_parameters", return_value=self.child("import time; time.sleep(30)")):
            with self.assertRaisesRegex(client.DemoError, "timed out"):
                await client.run_demo("list_open_issues", {}, timeout=0.5)

class AgentMCPTests(unittest.TestCase):
    def setUp(self):
        from unittest.mock import Mock
        from backend.agent.graph import Plan, ask_agent
        self.ask = ask_agent
        self.enterContext(patch.dict(os.environ, {
            SCOPE: "Org/Demo", "GITHUB_TOKEN": "test-token", "GEMINI_API_KEY": "dummy",
        }))
        self.store = Mock()
        self.store.search.return_value = [
            {"repository": "org/demo", "text": "stale", "chunk_id": "local",
             "url": "https://github.com/org/demo/issues/5"},
        ]
        self.planner = self.enterContext(patch("backend.agent.graph.plan_searches",
                                               return_value=Plan(missing_evidence=[], calls=[])))
        self.http = self.enterContext(patch("backend.connectors.github.httpx.get",
                                            side_effect=AssertionError("unexpected direct HTTP")))

    def tearDown(self):
        self.http.assert_not_called()

    def run_lists(self):
        return self.ask("List all open issues and milestones", self.store, "Org/Demo", mode="mcp")

    def calls(self, result):
        return [call for step in result["trace"] for call in step.get("calls", [])]

    def test_graph_two_reads_one_real_stdio_session(self):
        params = client.server_parameters()
        params.args = ["-c", FIXTURE]
        with patch.object(client, "server_parameters", return_value=params), \
             patch.object(client, "open_session", wraps=client.open_session) as opened:
            result = self.run_lists()
        opened.assert_called_once()
        self.store.search.assert_called_once()
        calls = self.calls(result)
        self.assertEqual([c["transport"] for c in calls], ["local", "mcp", "mcp"])
        self.assertTrue(all(c["success"] and c["ms"] >= 0 for c in calls))
        self.assertEqual(result["retrieval_count"], 3)
        self.assertIn("Open issues: 1", result["final_answer"])
        self.assertIn("Milestones: 0", result["final_answer"])
        self.assertEqual(result["citations"], ["S1", "S2", "S3"])
        self.assertTrue(all(row["origin"] == "live" for row in result["evidence"]))
        self.assertNotIn("test-token", str(result["trace"]))

    def test_graph_lookup_real_stdio(self):
        from backend.agent.graph import Plan
        self.planner.return_value = Plan(missing_evidence=["status"], calls=[
            {"name": "get_issue_by_reference", "arguments": {"reference": "B-21"}}])
        params = client.server_parameters()
        params.args = ["-c", FIXTURE]
        with patch.object(client, "server_parameters", return_value=params):
            result = self.ask("B-21 status?", self.store, "org/demo", mode="mcp")
        self.assertIn("#5", result["final_answer"])
        self.assertIn("open [S1]", result["final_answer"])
        self.assertEqual(result["evidence"][0]["url"], "https://github.com/org/demo/issues/5")
        self.assertEqual(self.calls(result)[1]["transport"], "mcp")

    def test_wrong_config_rejected_before_launch(self):
        with patch.dict(os.environ, {SCOPE: "other/demo"}), patch.object(client, "open_session") as start:
            result = self.run_lists()
        start.assert_not_called()
        self.assertEqual(self.calls(result)[1]["error"], "scope_mismatch")
        self.assertEqual(result["evidence"], [])

    def test_server_startup_failure(self):
        with patch.object(client, "open_session", side_effect=OSError("private detail")) as start:
            result = self.run_lists()
        start.assert_called_once()
        self.assertIn("unavailable", result["final_answer"])
        self.assertNotIn("private detail", str(result))
        self.assertEqual(self.calls(result)[1]["error"], "startup_failed")

    def test_disconnect_timeout_and_bad_scope(self):
        from contextlib import asynccontextmanager
        from unittest.mock import AsyncMock, Mock

        closed = []
        session = AsyncMock()
        @asynccontextmanager
        async def fake_session(params):
            try:
                yield session, APPROVED
            finally:
                closed.append(True)

        for error, expected in [(TimeoutError(), "timeout"), (EOFError(), "disconnected"),
                                (Mock(is_error=False, structured_content={
                                    "repository": "org/demo", "records": [{"repository": "other/demo"}]
                                }), "scope_mismatch")]:
            with self.subTest(expected=expected), patch.object(client, "open_session", fake_session):
                session.call_tool.side_effect = [error]
                result = self.run_lists()
                self.assertEqual(self.calls(result)[1]["error"], expected)
                self.assertEqual(result["retrieval_count"], 3)
                self.assertEqual(result["citations"], [])
        self.assertEqual(len(closed), 3)
        self.assertEqual(session.call_tool.await_count, 3)

    def test_no_mcp_start_for_local_request(self):
        with patch.object(client, "open_session") as start, \
             patch("backend.rag.pipeline.generate", return_value="Local [S1]"):
            result = self.ask("Background?", self.store, "org/demo", mode="mcp")
        start.assert_not_called()
        self.assertEqual(self.calls(result)[0]["transport"], "local")

    def test_discovery_mismatch_rejected(self):
        code = FIXTURE.replace("import httpx", "import httpx\nimport backend.mcp.server as svc\nsvc.APPROVED = ('list_open_issues',)")
        params = client.server_parameters()
        params.args = ["-c", code]
        with patch.object(client, "server_parameters", return_value=params):
            result = self.run_lists()
        self.assertEqual(self.calls(result)[1]["error"], "discovery_mismatch")
        self.assertEqual(result["evidence"], [])

    def test_invalid_arguments_cannot_start_session(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        bad = SimpleNamespace(name="list_open_issues", arguments=Mock())
        bad.arguments.model_dump.return_value = {"repository": "other/demo"}
        request = client.RequestClient("org/demo")
        with patch.object(client, "server_parameters") as params:
            with self.assertRaisesRegex(client.MCPFailure, "invalid_arguments"):
                request.call(bad)
            params.assert_not_called()
        request.close()

    def test_citation_scope_is_checked(self):
        row = dict(repository="org/demo", origin="live", retrieved_at="now", complete=True,
                   source_type="issue", chunk_id="org/demo:github:issue:1#live",
                   source_id="org/demo:github:issue:1", title="Issue", text="Test", number=1,
                   status="open", url="https://github.com/other/demo/issues/1")
        row["source"] = row["url"]
        with self.assertRaisesRegex(client.MCPFailure, "scope_mismatch"):
            client.validate_result({"repository": "org/demo", "records": [row]},
                                   "org/demo", "get_issue_by_reference")

    def test_conversation_followup_uses_fresh_mcp_session(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from backend.agent.graph import Plan
        from backend.demo_chat import chat
        from backend.memory.store import MemoryStore

        folder = self.enterContext(TemporaryDirectory())
        memory = MemoryStore("org/demo", "chat", path=Path(folder) / "chat.db")
        self.addCleanup(memory.close)
        from contextlib import redirect_stdout
        from io import StringIO
        from backend.demo_chat import display

        memory.set_preference("detail", "concise")
        memory.set_preference("sources", "compact")
        self.planner.side_effect = [
            Plan(missing_evidence=["status"], calls=[
                {"name": "get_issue_by_reference", "arguments": {"reference": "B-21"}}]),
            Plan(missing_evidence=[], calls=[]),
        ]
        params = client.server_parameters()
        params.args = ["-c", FIXTURE]
        with patch.object(client, "server_parameters", return_value=params), \
             patch("backend.rag.pipeline.generate", return_value="[S1]") as generate:
            _, first = chat(memory, self.store, "Check the current status of B-21.", "mcp")
            self.assertIn("open [S1]", first["final_answer"])
            # The issue closes between turns. Reusing the first answer would be wrong.
            params.args = ["-c", FIXTURE.replace("'state': 'open'", "'state': 'closed'")]
            resolved, result = chat(memory, self.store, "Is it still open?", "mcp")
        self.assertEqual(resolved, "Is B-21 still open?")
        output = StringIO()
        with redirect_stdout(output):
            display(result, memory.preferences())
        self.assertIn("B-21 matches GitHub issue #5, which is closed [S1].", output.getvalue())
        self.assertIn("[S1] https://github.com/org/demo/issues/5", output.getvalue())
        self.assertEqual(self.calls(result)[1]["transport"], "mcp")
        self.assertEqual(result["retrieval_count"], 2)
        self.assertEqual(result["citations"], ["S1"])
        self.assertEqual(result["evidence"][0]["origin"], "live")
        generate.assert_not_called()
