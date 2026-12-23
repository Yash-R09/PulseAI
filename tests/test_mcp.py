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
