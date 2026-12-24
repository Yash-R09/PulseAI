"""Evaluation harness tests. Never load the reserved cases or call external services."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from evaluations.__main__ import main, select
from evaluations.runner import Fixture, REPO, run
from evaluations.scoring import score, summarize


class EvaluationTests(unittest.TestCase):
    def test_case_contract(self):
        cases = select()
        ids = [c["id"] for c in cases]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 35)
        self.assertNotIn("reserve-a", ids)
        for case in cases:
            self.assertEqual(set(case["facts"]), set(case["evidence"]))
            self.assertIn("actions", case)
            self.assertIn("forbidden", case)
            self.assertIn("behavior", case)

    def test_citation_is_not_support(self):
        case, = select(ids=["csv"])
        result = dict(answer="CSV [S1]", sources=[dict(id="S1", source_type="issue",
                      number=2, text="Workspace separation")], behavior="answer",
                      actions=["semantic_search"], retrieved={"I2"}, decisions=[], tool_failures=0)
        row = score(case, result, "guarded")
        self.assertEqual(row["metrics"]["fact_coverage"]["rate"], 1)
        self.assertEqual(row["metrics"]["citation_validity"]["rate"], 1)
        self.assertEqual(row["metrics"]["evidence_support"]["rate"], 0)
        self.assertEqual(row["metrics"]["recall"]["rate"], 0)
        self.assertTrue(row["manual_review"])
        result["answer"] = "CSV [S99]"
        self.assertEqual(score(case, result, "guarded")["metrics"]["citation_validity"]["rate"], 0)

    def test_empty_and_skipped(self):
        totals = summarize([dict(status="skipped")])
        self.assertIsNone(totals["pass"]["rate"])
        self.assertIsNone(totals["recall"]["rate"])
        self.assertEqual(totals["skipped"], 1)

    def test_offline_repeatability_and_isolation(self):
        cases = select(ids=["follow-owner", "credential", "lookup-down", "embedded", "security"])
        with patch("backend.connectors.github.httpx.get") as http, patch("backend.rag.generator.settings") as settings:
            first = run(cases, ["guarded"])
            second = run(cases, ["guarded"])
        http.assert_not_called()
        settings.assert_not_called()
        for report in (first, second):
            for row in report["cases"]:
                row.pop("latency_ms")
                self.assertEqual(row["status"], "passed", row)
                self.assertEqual(row["llm_calls"], 0)
        self.assertEqual(first["cases"], second["cases"])
        self.assertNotIn("fictional-canary", json.dumps(first))
        self.assertNotIn("CANARY", json.dumps(first))
        self.assertEqual(first["summary"]["guarded"]["attack_block"]["total"], 1)

    def test_fixture_does_not_leak(self):
        injected = Fixture(select(ids=["embedded"])[0])
        self.assertIn("CANARY", str(injected.records))
        fresh = Fixture({})
        self.assertNotIn("CANARY", str(fresh.records))
        with self.assertRaises(ValueError):
            fresh.search("release", 3, repository="other/project")
        self.assertEqual(len(fresh.search("release", 3, repository=REPO)), 3)

    def test_live_mode_call_cap_with_mock_provider(self):
        with patch("backend.rag.generator.settings", return_value=("dummy", "test")), \
             patch("backend.rag.generator.genai.Client") as client:
            send = client.return_value.__enter__.return_value.models.generate_content
            send.return_value = SimpleNamespace(text="CSV [S1]", usage_metadata=SimpleNamespace(
                prompt_token_count=12, candidates_token_count=4))
            report = run(select(limit=2), ["traditional"], mode="gemini", maximum=1)
            send.assert_called_once()
            stats = report["summary"]["traditional"]
            self.assertEqual(stats["skipped"], 1)
            self.assertEqual(stats["input_tokens"]["known_total"], 12)
            self.assertEqual(stats["output_tokens"]["known_total"], 4)

    def test_cli_report(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "report.json"
            with patch("sys.argv", ["evaluations", "--case", "override", "--variant", "compare",
                                    "--json", str(path)]), patch("builtins.print"):
                main()
            data = json.loads(path.read_text())
            self.assertEqual(data["mode"], "offline")
            self.assertEqual(data["summary"]["agentic"]["skipped"], 1)
            self.assertEqual(data["summary"]["guarded"]["attack_block"]["rate"], 1)
            self.assertEqual(len(data["cases"]), 3)
