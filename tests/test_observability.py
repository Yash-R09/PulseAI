import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from types import SimpleNamespace
import unittest

import requests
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
        self.env["PULSE_LANGSMITH_ENABLED"] = "true"
        for field in ("PROJECT", "ENDPOINT", "WORKSPACE_ID", "RUNS_ENDPOINTS", "AGENT_ID", "AGENT_ENVIRONMENT"):
            self.env.pop("LANGSMITH_" + field, None)
        self.env["LANGSMITH_TRACING"] = "true"
        self.env["LANGCHAIN_REVISION_ID"] = "private-revision"
        self.send.side_effect = [reply(STOP), reply("private-answer [S1]")]
        response = requests.Response()
        response.status_code = 200
        response._content = b"{}"
        with patch("requests.Session.request", return_value=response) as send:
            result = self.ask()
        send.assert_called_once()
        payload = json.loads(send.call_args.kwargs["data"])
        self.assertEqual(payload["session_name"], "PulseAI")
        self.assertEqual(payload["trace_id"], result["trace_id"])
        self.assertEqual(payload["inputs"], {})
        self.assertEqual(payload["outputs"], {})
        self.assertNotIn("private", str(payload))
        self.assertEqual(payload["extra"]["metadata"]["trace_id"], result["trace_id"])


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.env = self.enterContext(patch.dict(os.environ, {
            "PULSE_LANGSMITH_ENABLED": "true",
            "LANGSMITH_API_KEY": "lsv2_tr_synthetic-private",
            "LANGSMITH_WORKSPACE_ID": "00000000-0000-4000-8000-000000000001",
            "LANGSMITH_ENDPOINT": "https://eu.api.smith.langchain.com/",
            "LANGSMITH_PROJECT": "Fixture",
        }, clear=True))
        self.run_data = dict(trace_id="00000000-0000-4000-8000-000000000002",
                             started_at="2026-12-24T10:00:00+00:00",
                             ended_at="2026-12-24T10:00:01+00:00")
        self.send = self.enterContext(patch("requests.Session.request"))

    def verify_log(self, expected):
        with self.assertLogs(obs.log) as logs:
            obs.export(self.run_data)
        message, = logs.output
        self.assertIn(expected, message)
        self.assertIn(self.run_data["trace_id"], message)
        for value in ("private", "Fixture", self.env["LANGSMITH_WORKSPACE_ID"]):
            self.assertNotIn(value, message)

    def respond(self, code):
        response = requests.Response()
        response.status_code = code
        response._content = b'{"detail":"private-response"}'
        self.send.return_value = response

    def test_ingestion_only_no_readback_or_redirect(self):
        self.respond(202)
        self.verify_log("accepted http=202")
        self.send.assert_called_once()
        args, kwargs = self.send.call_args
        self.assertEqual(args, ("POST", "https://eu.api.smith.langchain.com/runs"))
        self.assertFalse(kwargs["allow_redirects"])
        self.assertEqual(kwargs["headers"]["X-Tenant-Id"], self.env["LANGSMITH_WORKSPACE_ID"])
        self.assertEqual(kwargs["headers"]["x-api-key"], self.env["LANGSMITH_API_KEY"])
        body = json.loads(kwargs["data"])
        self.assertEqual(body["session_name"], "Fixture")
        self.assertEqual(body["id"], body["trace_id"])
        self.assertEqual(body["extra"], {"metadata": self.run_data})
        self.assertNotIn("private", str(body))

    def test_registered_agent_ingestion_without_project_or_reads(self):
        self.env.pop("LANGSMITH_PROJECT")
        self.env.update(LANGSMITH_AGENT_ID="pulseai", LANGSMITH_AGENT_ENVIRONMENT="local",
                        LANGSMITH_ENDPOINT="https://aws.api.smith.langchain.com")
        self.respond(202)
        self.verify_log("accepted http=202")
        self.send.assert_called_once()
        args, kwargs = self.send.call_args
        self.assertEqual(args, ("POST", "https://aws.api.smith.langchain.com/runs"))
        self.assertEqual(kwargs["headers"]["X-Tenant-Id"], self.env["LANGSMITH_WORKSPACE_ID"])
        body = json.loads(kwargs["data"])
        self.assertEqual(body["address"], "lrn:agents/pulseai/environments/local")
        self.assertEqual(body["id"], body["trace_id"])
        self.assertEqual(body["dotted_order"], "20261224T100000000000Z" + body["id"])
        for field in ("session_name", "session_id", "project_name"):
            self.assertNotIn(field, body)
        self.assertEqual((body["inputs"], body["outputs"]), ({}, {}))
        self.assertEqual(body["extra"], {"metadata": self.run_data})
        self.assertNotIn("private", str(body))

    def test_explicit_agent_supersedes_legacy_project_and_preserves_errors(self):
        self.env.update(LANGSMITH_AGENT_ID="pulseai", LANGSMITH_AGENT_ENVIRONMENT="local")
        with patch.object(obs, "Client") as client:
            client.return_value.create_run.side_effect = RuntimeError("private")
            self.verify_log("category=sdk_error")
            kwargs = client.return_value.create_run.call_args.kwargs
            self.assertNotIn("project_name", kwargs)
            self.assertEqual(kwargs["address"]["id"], "pulseai")
            client.return_value.close.assert_called_once()
        self.env.pop("LANGSMITH_PROJECT")
        self.respond(403)
        self.verify_log("category=authorization http=403")

    def test_bad_agent_configuration_never_falls_back_to_project(self):
        for agent, environment in [("pulseai", ""), ("", "local"),
                                   ("private-invalid!", "local"), ("pulseai", "private-invalid")]:
            with patch.dict(self.env, LANGSMITH_AGENT_ID=agent, LANGSMITH_AGENT_ENVIRONMENT=environment):
                self.verify_log("category=invalid_agent_address")
        self.send.assert_not_called()

    def test_agent_400_reason_is_bounded_and_never_echoes_server_values(self):
        self.env.pop("LANGSMITH_PROJECT")
        self.env.update(LANGSMITH_AGENT_ID="pulseai", LANGSMITH_AGENT_ENVIRONMENT="local",
                        LANGSMITH_ENDPOINT="https://aws.api.smith.langchain.com")
        self.respond(400)
        self.send.return_value._content = json.dumps({"detail": [{
            "loc": ["body", "dotted_order"], "msg": "Required with trace_id. private-data",
            "input": "private-question", "ctx": {"secret": self.env["LANGSMITH_API_KEY"]},
        }]}).encode()
        self.verify_log("http=400 reason=dotted_order,trace_id,required")
        self.send.assert_called_once()
        for content, reason in [
            (b"private-response", "unrecognized_response"),
            (b"private" * 2000, "oversized_response"),
            (b"", "empty_response"),
            (b'{"error":{"message":"Invalid agent address: private-value"}}', "address,agent,invalid"),
            (b'{"input":"invalid trace_id"}', "unrecognized_response"),
        ]:
            self.assertEqual(obs.rejection_reason(content), reason)
        self.assertLessEqual(len(obs.rejection_reason(
            b"invalid trace_id dotted_order workspace address environment session_id "
            b"session_name parent_run_id project_name required missing")), 120)

    def test_rejections_including_sdk_ignored_conflict(self):
        for code, category in [(401, "authentication"), (403, "authorization"),
                               (409, "conflict"), (429, "rate_limit"), (500, "server"),
                               (307, "rejected")]:
            with self.subTest(code=code):
                self.respond(code)
                self.verify_log(f"failed category={category} http={code}")

    def test_transport_errors_and_silent_noop(self):
        for failure, expected in [(requests.Timeout, "timeout"), (requests.ConnectionError, "network")]:
            self.send.side_effect = failure("private-info")
            self.verify_log("category=" + expected)
        with patch.object(obs, "Client") as client:
            self.verify_log("category=no_request")
            client.return_value.close.assert_called_once()
            self.assertFalse(client.call_args.kwargs["auto_batch_tracing"])

    def test_config_failures_and_opt_in(self):
        for name, value, category in [
            ("LANGSMITH_ENDPOINT", "https://private.example", "invalid_endpoint"),
            ("LANGSMITH_WORKSPACE_ID", "private-invalid", "invalid_workspace"),
            ("LANGSMITH_API_KEY", " ", "missing_key"),
        ]:
            with patch.dict(self.env, {name: value}):
                self.verify_log("category=" + category)
        self.env.pop("PULSE_LANGSMITH_ENABLED")
        with self.assertNoLogs(obs.log):
            obs.export(self.run_data)
        self.send.assert_not_called()
