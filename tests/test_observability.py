import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import UUID

from backend import observability as obs
from backend.agent.graph import ask_agent
from backend.rag.generator import GenerationError

STOP = '{"missing_evidence":[],"calls":[]}'


def reply(text, inputs=10, outputs=2):
    return SimpleNamespace(text=text, usage_metadata=SimpleNamespace(
        prompt_token_count=inputs, candidates_token_count=outputs))


class TraceTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.env = self.enterContext(patch.dict(os.environ, {
            "PULSE_TRACE_DB": str(Path(folder) / "test.sqlite3"),
            "PULSE_LANGSMITH_ENABLED": "false", "LANGSMITH_API_KEY": "private-key",
        }))
        self.enterContext(patch("backend.rag.generator.settings", return_value=("private-key", "test")))
        gemini = self.enterContext(patch("backend.rag.generator.genai.Client"))
        self.send = gemini.return_value.__enter__.return_value.models.generate_content
        self.store = Mock()
        self.store.search.return_value = [dict(repository="private/org", text="private-data",
                                               chunk_id="private-id")]

    def ask(self, question="private-question"):
        return ask_agent(question, self.store, "private/org")

    def rows(self):
        with closing(obs.database()) as db:
            return {k: json.loads(v) for k, v in db.execute("SELECT id, metrics FROM runs")}

    def test_repair_usage_and_privacy(self):
        self.send.side_effect = [reply(STOP), reply("private-answer [S4]"), reply("fixed [S1]")]
        with patch.object(obs, "Client") as client:
            result = self.ask()
            client.assert_not_called()
        UUID(result["trace_id"])
        run = self.rows()[result["trace_id"]]
        self.assertNotIn("private", json.dumps(run))
        self.assertEqual((run["input_tokens"], run["output_tokens"], run["llm_calls"]), (30, 6, 3))
        self.assertEqual(run["repair"], "succeeded")
        self.assertEqual(run["citation_validation"], "valid")
        self.assertEqual(run["nodes"][1]["outcome"], "stop")
        self.assertEqual(run["nodes"][0]["calls"][0]["transport"], "local")
        self.assertEqual(run["retrieval_count"], 1)
        self.assertTrue(all(n["ms"] >= 0 for n in run["nodes"]))

    def test_failed_repair_unknown_tokens_and_summary(self):
        self.send.side_effect = [reply(STOP), reply("bad [S9]", None), reply("bad [S8]")]
        metrics = self.ask()["metrics"]
        self.assertEqual(metrics["fallback"], "fallback")
        self.assertEqual(metrics["repair"], "failed")
        self.assertIsNone(metrics["input_tokens"])
        self.assertEqual(metrics["output_tokens"], 6)
        self.store.search.side_effect = RuntimeError("private")
        self.ask()
        report = obs.summary()
        self.assertEqual(report["requests"], 2)
        self.assertEqual(report["input_tokens"]["unknown_requests"], 1)
        self.assertEqual(report["tools"]["semantic_search"]["failure_rate"], .5)
        times = [r["agent_ms"] for r in self.rows().values()]
        self.assertEqual(report["p95_ms"], max(times))
        self.assertEqual(report["average_ms"], round(sum(times)/2, 2))

    def test_exception_is_recorded_without_details(self):
        self.send.side_effect = [reply(STOP), RuntimeError("private-error")]
        with self.assertRaises(GenerationError):
            self.ask()
        run, = self.rows().values()
        self.assertFalse(run["success"])
        self.assertEqual(run["llm_calls"], 2)
        self.assertIsNone(run["output_tokens"])
        self.assertNotIn("private", str(run))

    def test_concurrent_usage(self):
        barrier = Barrier(4)
        def provider(contents, **kwargs):
            barrier.wait(timeout=10)
            number = int(json.loads(contents)["question"])
            return reply(STOP if "tools" in json.loads(contents) else "ok [S1]", number, 0)
        self.send.side_effect = provider
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(self.ask, ["1", "2", "3", "4"]))
        rows = self.rows()
        self.assertEqual(len(rows), 4)
        for i, result in enumerate(results, 1):
            row = rows[result["trace_id"]]
            self.assertEqual((row["input_tokens"], row["output_tokens"]), (2*i, 0))
            self.assertEqual(row["llm_calls"], 2)

    def test_export_payload_and_failure_isolation(self):
        self.env["PULSE_LANGSMITH_ENABLED"] = "true"
        self.send.side_effect = [reply(STOP), reply("private-answer [S1]")]
        with patch.object(obs, "Client") as client:
            send = client.return_value.create_run
            send.side_effect = RuntimeError("private-error")
            with self.assertLogs(obs.log) as logs:
                result = self.ask()
            send.assert_called_once()
            self.assertNotIn("private", str(send.call_args) + str(logs.output))
            self.assertEqual(send.call_args.kwargs["extra"]["metadata"], self.rows()[result["trace_id"]])
            self.assertTrue(client.call_args.kwargs["omit_traced_runtime_info"])
            self.assertEqual(result["final_answer"], "private-answer [S1]")


    def test_sdk_wire_payload(self):
        from requests import Response
        self.env["PULSE_LANGSMITH_ENABLED"] = "true"
        self.env["LANGSMITH_TRACING"] = "true"
        self.env["LANGCHAIN_REVISION_ID"] = "private-revision"
        self.send.side_effect = [reply(STOP), reply("private-answer [S1]")]
        response = Response()
        response.status_code = 200
        response._content = b"{}"
        with patch("requests.Session.request", return_value=response) as send:
            result = self.ask()
        send.assert_called_once()
        payload = json.loads(send.call_args.kwargs["data"])
        self.assertEqual(payload["inputs"], {})
        self.assertEqual(payload["outputs"], {})
        self.assertNotIn("private", str(payload))
        self.assertEqual(payload["extra"]["metadata"]["trace_id"], result["trace_id"])
