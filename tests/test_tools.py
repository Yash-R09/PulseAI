import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from pydantic import ValidationError

from backend.agent.graph import ask_agent
from backend.agent.tools import ToolCall, dispatch

REPO = "org/demo"
ISSUE = {"id": 901, "number": 5, "state": "open", "title": "B-21 Slow export",
         "html_url": "https://github.com/org/demo/issues/5", "body": "Tune query"}
OTHER = dict(ISSUE, id=902, number=21, title="B-210 unrelated", state="closed")
LOOKUP = {"name": "get_issue_by_reference", "arguments": {"reference": "B-21"}}
OPEN = {"name": "list_open_issues", "arguments": {}}
DATES = {"name": "list_milestones", "arguments": {}}


def plan(*calls):
    return SimpleNamespace(text=json.dumps({"calls": calls, "missing_evidence": ["status"]}))


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"GITHUB_TOKEN": "private-test-value"}))
        self.get = self.enterContext(patch("backend.connectors.github.httpx.get"))
        self.get.return_value = httpx.Response(200, json=[ISSUE, OTHER])
        self.store = Mock()
        self.store.search.return_value = [
            {"chunk_id": "local", "repository": REPO, "text": "Old release status"},
            {"chunk_id": "outside", "repository": "elsewhere/demo", "text": "OUTSIDE"},
        ]
        self.enterContext(patch("backend.rag.generator.settings", return_value=("mock", "mock")))
        client = self.enterContext(patch("backend.rag.generator.genai.Client"))
        self.send = client.return_value.__enter__.return_value.models.generate_content

    def invoke(self, spec):
        return dispatch(ToolCall.model_validate(spec), self.store, REPO)

    def test_reference_is_not_number(self):
        row, = self.invoke(LOOKUP)
        self.assertEqual(row["url"], ISSUE["html_url"])
        self.assertEqual(row["origin"], "live")
        self.assertEqual(row["repository"], REPO)
        self.assertTrue(row["retrieved_at"])
        self.assertEqual(self.get.call_args.args[0], "https://api.github.com/repos/org/demo/issues")
        self.assertEqual(self.invoke(dict(LOOKUP, arguments={"reference": "#21"}))[0]["status"], "closed")
        self.get.return_value = httpx.Response(200, json=[dict(OTHER, labels=[{"name": "b-21"}])])
        self.assertEqual(self.invoke(LOOKUP)[0]["status"], "closed")

    def test_lists(self):
        summary, issue = self.invoke(OPEN)
        self.assertTrue(summary["complete"])
        self.assertEqual(issue["status"], "open")
        self.get.return_value = httpx.Response(200, json=[dict(ISSUE, due_on="2027-01-15")])
        summary, milestone = self.invoke(DATES)
        self.assertIn("2027-01-15", milestone["text"])
        self.assertTrue(self.get.call_args.args[0].endswith("/milestones"))

    def test_reject_unapproved_calls(self):
        for spec in (dict(OPEN, name="close_issue"), dict(OPEN, arguments={"repo": "x/y"}),
                     dict(LOOKUP, arguments={"reference": "21"}),
                     dict(LOOKUP, arguments={"reference": "B-21", "repository": "x/y"}),
                     dict(OPEN, arguments={"query": "wrong"}),
                     {"name": "semantic_search", "arguments": {"query": " "}}):
            with self.subTest(spec=spec), self.assertRaises(ValidationError):
                self.invoke(spec)
        self.get.assert_not_called()

    def test_mixed_budget_scope_and_trace(self):
        search = {"name": "semantic_search", "arguments": {"query": "deadline"}}
        self.send.side_effect = [plan(LOOKUP, OPEN, DATES), plan(OPEN, DATES, search),
                                 SimpleNamespace(text="Open [S2]")]
        result = ask_agent("B-21?", self.store, REPO)
        self.assertEqual(result["rounds"], 2)
        self.assertEqual(result["retrieval_count"], 5)
        self.assertEqual(self.get.call_count, 3)
        self.assertEqual(result["evidence"][0]["origin"], "snapshot")
        self.assertEqual(result["evidence"][1]["url"], ISSUE["html_url"])
        self.assertEqual(result["citations"], ["S2"])
        for call in self.send.call_args_list:
            self.assertNotIn("OUTSIDE", call.kwargs["contents"])
        calls = [c for step in result["trace"] for c in step.get("calls", [])]
        self.assertEqual(calls[1]["args"], LOOKUP["arguments"])
        self.assertTrue(all(c["success"] and c["ms"] >= 0 for c in calls))
        self.assertNotIn("private-test-value", str(result["trace"]))

    def test_timeout_and_redaction(self):
        self.get.side_effect = httpx.ReadTimeout("private-test-value")
        self.send.side_effect = [plan(LOOKUP), plan(), SimpleNamespace(text="Snapshot [S1]")]
        with self.assertRaises(ValueError):
            ask_agent("private-test-value", self.store, REPO)
        self.send.assert_not_called()
        result = ask_agent("Project background?", self.store, REPO)
        self.assertEqual(result["retrieval_count"], 2)
        self.assertIn("lookup failed", result["final_answer"])
        self.assertFalse(result["trace"][2]["calls"][0]["success"])
        self.assertNotIn("private-test-value", str(result["trace"]))

    def test_incomplete_scan_does_not_generate_total(self):
        self.get.return_value = httpx.Response(200, json=[ISSUE],
                                              headers={"Link": '<https://example.org>; rel="next"'})
        self.send.side_effect = [plan(OPEN)]
        result = ask_agent("How many open issues?", self.store, REPO)
        self.assertIn("total unknown", result["final_answer"])
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual(result["citations"], ["S2"])

    def test_planner_cannot_infer_number_from_project_key(self):
        wrong = dict(LOOKUP, arguments={"reference": "#21"})
        self.send.side_effect = [plan(wrong), SimpleNamespace(text="Snapshot [S1]")]
        result = ask_agent("B-21 status?", self.store, REPO)
        self.assertEqual(result["retrieval_count"], 2)
        self.assertEqual(result["executed"][-1].arguments.reference, "B-21")
        self.assertIn("#5", result["final_answer"])

    def test_status_lookup_failure_cannot_reuse_snapshot(self):
        self.store.search.return_value = [{"repository": REPO, "chunk_id": "old", "text": "B-21 open"}]
        self.get.side_effect = httpx.TimeoutException("timeout")
        self.send.side_effect = [plan()]
        result = ask_agent("Is B-21 still open?", self.store, REPO)
        self.assertIn("Could not verify B-21 live", result["final_answer"])
        self.assertEqual(result["citations"], [])
        self.assertEqual(result["retrieval_count"], 2)

    def test_invalid_plan_never_dispatches(self):
        self.send.side_effect = [plan(dict(OPEN, arguments={"repository": "other/repo"})),
                                 SimpleNamespace(text="Snapshot [S1]")]
        result = ask_agent("Open?", self.store, REPO)
        self.assertEqual(result["trace"][1]["outcome"], "planner_failed")
        self.get.assert_not_called()

    def test_direct_lookup_uses_live_identity_status_and_skips_replanning(self):
        self.store.search.return_value = [dict(repository=REPO, chunk_id="old", source_type="issue",
                                               number=5, status="closed", text="B-21 closed")]
        self.send.side_effect = [plan(LOOKUP)]
        result = ask_agent("Check the current GitHub status of B-21. Which issue number matches it?",
                           self.store, REPO)
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual(result["retrieval_count"], 2)
        row, = result["evidence"]
        self.assertEqual((row["reference"], row["number"], row["status"]), ("B-21", 5, "open"))
        self.assertEqual(row["url"], ISSUE["html_url"])
        self.assertEqual(row["origin"], "live")
        self.assertIn("#5", result["final_answer"])
        self.assertIn("open [S1]", result["final_answer"])
        self.assertNotIn("closed", result["final_answer"])

    def test_failed_replanning_preserves_live_facts(self):
        for failure, category in [(TimeoutError("private-test-value"), "timeout"),
                                  (SimpleNamespace(text="private-test-value"), "invalid_json"),
                                  (SimpleNamespace(text="{}"), "invalid_schema"),
                                  (SimpleNamespace(text=""), "empty_response")]:
            with self.subTest(category=category):
                self.send.side_effect = [plan(LOOKUP), failure, SimpleNamespace(text="Issue #5 [S2].")]
                result = ask_agent("B-21 status and release blockers?", self.store, REPO)
                diagnostic = result["trace"][3]
                self.assertEqual(diagnostic["outcome"], "planner_failed")
                self.assertEqual(diagnostic["category"], category)
                self.assertEqual(diagnostic["after_calls"], 2)
                self.assertNotIn("private-test-value", str(result["trace"]))
                self.assertIn("open [S2]", result["final_answer"])
                self.assertEqual(result["citations"], ["S2"])

    def test_incomplete_compound_answer(self):
        self.get.return_value = httpx.Response(200, json=[dict(ISSUE, state="closed")])
        self.store.search.return_value = [dict(repository=REPO, chunk_id="stale",
                                               url=ISSUE["html_url"], text="B-21 open")]
        self.send.side_effect = [plan(LOOKUP), plan(), SimpleNamespace(text="Issue #5 matches [S1].")]
        result = ask_agent("Is B-21 closed and why?", self.store, REPO)
        prompt = json.loads(self.send.call_args.kwargs["contents"])
        row, = prompt["evidence"]
        self.assertEqual((row["number"], row["status"]), (5, "closed"))
        self.assertNotIn("B-21 open", str(prompt))
        self.assertIn("closed [S1]", result["final_answer"])

    def test_planning_and_generation_rate_limit(self):
        error = RuntimeError("private-test-value")
        error.code = 429
        self.send.side_effect = [plan(LOOKUP), error, error]
        result = ask_agent("B-21 status and deadlines?", self.store, REPO)
        self.assertEqual(result["trace"][3]["category"], "rate_limit")
        self.assertIn("open [S2]", result["final_answer"])
        self.assertNotIn("private-test-value", str(result["trace"]))

    def test_due_date_is_not_a_release_time(self):
        for due in ("2027-01-15", "2027-01-15T07:00:00Z", "2027-01-15T11:30:00Z"):
            self.get.return_value = httpx.Response(200, json=[dict(ISSUE, title="Rollout", due_on=due)])
            self.send.side_effect = [plan(DATES), plan(), SimpleNamespace(text="QA required [S1].\nRelease at 17:00 IST [S3].")]
            result = ask_agent("Exact milestone release time?", self.store, REPO)
            row = result["evidence"][2]
            self.assertEqual((row["due_on"], row["due_precision"]), ("2027-01-15", "date"))
            self.assertIn("2027-01-15", result["final_answer"])
            self.assertNotIn("17:00", result["final_answer"])
            self.assertIn("do not verify", result["final_answer"])
            self.assertIn("QA required [S1]", result["final_answer"])
            self.assertEqual(result["citations"], ["S1", "S3"])

    def test_complete_multi_tool_listing_skips_generation(self):
        self.store.search.return_value = [dict(repository=REPO, chunk_id="old", url=ISSUE["html_url"],
                                               text="Stale", status="closed")]
        issues = [dict(ISSUE, id=i, number=i, title=f"[B-{i}] Fix",
                       html_url=f"https://github.com/{REPO}/issues/{i}") for i in range(1, 6)]
        dates = [dict(ISSUE, id=i, number=i, title=f"Release {i}", due_on=f"2027-01-1{i}T11:30:00Z",
                      html_url=f"https://github.com/{REPO}/milestone/{i}") for i in range(1, 4)]
        self.get.side_effect = [httpx.Response(200, json=issues), httpx.Response(200, json=dates)]
        self.send.side_effect = [plan(OPEN, DATES)]
        result = ask_agent("List all open issues and milestones. Is the exact release time confirmed?",
                           self.store, REPO)
        self.assertEqual(result["trace"][-1]["mode"], "structured_list")
        self.assertEqual(result["retrieval_count"], 3)
        self.assertEqual(self.send.call_count, 1)
        self.assertIn("Open issues: 5", result["final_answer"])
        self.assertIn("Milestones: 3", result["final_answer"])
        self.assertIn("2027-01-13", result["final_answer"])
        self.assertNotIn("11:30", result["final_answer"])
        self.assertNotIn("Stale", str(result["evidence"]))
        self.assertEqual(result["citations"], [f"S{i}" for i in range(1, 11)])
        self.assertEqual(result["citations"], [s["id"] for s in result["evidence"]])

    def test_planner_stop_cannot_skip_required_live_lists(self):
        cases = [
            ("List all open issues", ["issues"]),
            ("Show all milestones", ["milestones"]),
            ("List all currently open GitHub issues and milestones with their deadlines. "
             "Is the exact rollout time confirmed?", ["issues", "milestones"]),
        ]
        for question, endpoints in cases:
            with self.subTest(question=question):
                self.get.reset_mock()
                self.send.reset_mock()
                self.send.side_effect = [plan()]
                self.get.side_effect = [httpx.Response(200, json=[ISSUE]) for _ in endpoints]
                result = ask_agent(question, self.store, REPO)
                self.assertEqual(self.send.call_count, 1)
                self.assertEqual(result["retrieval_count"], 1 + len(endpoints))
                self.assertEqual(result["trace"][1]["planner_outcome"], "stop")
                self.assertEqual(result["trace"][-1]["mode"], "structured_list")
                self.assertEqual([c.args[0] for c in self.get.call_args_list],
                                 [f"https://api.github.com/repos/{REPO}/{e}" for e in endpoints])
                self.assertNotIn("Old release status", result["final_answer"])
                self.assertNotIn("Never infer", result["final_answer"])
                self.assertNotIn("time [", result["final_answer"])
                self.assertTrue(result["citations"])

    def test_required_reads_work_without_snapshot_or_planner(self):
        self.store.search.return_value = []
        self.send.side_effect = TimeoutError("secret")
        self.get.return_value = httpx.Response(200, json=[])
        result = ask_agent("List all open issues and milestones", self.store, REPO)
        self.assertEqual(result["retrieval_count"], 3)
        self.assertIn("Open issues: 0", result["final_answer"])
        self.assertIn("Milestones: 0", result["final_answer"])
        self.assertNotIn("secret", str(result))

    def test_required_list_unavailable_preserves_other_list(self):
        self.send.side_effect = [plan(OPEN)]
        self.get.side_effect = [httpx.Response(200, json=[ISSUE]), httpx.Response(403)]
        result = ask_agent("List all open issues and milestones", self.store, REPO)
        self.assertIn("Milestones unavailable", result["final_answer"])
        self.assertIn("Open issues: 1", result["final_answer"])
        self.assertEqual(result["trace"][-1]["mode"], "partial")
        self.assertEqual(result["retrieval_count"], 3)

    def test_unavailable_is_not_zero(self):
        self.send.side_effect = [plan()]
        self.get.side_effect = httpx.ReadTimeout("private")
        result = ask_agent("Show all milestones", self.store, REPO)
        self.assertIn("unavailable", result["final_answer"])
        self.assertEqual(result["citations"], [])
        self.assertEqual(result["evidence"], [])

    def test_detail_cap_is_disclosed(self):
        self.send.side_effect = [plan()]
        rows = [dict(ISSUE, id=i, number=i) for i in range(1, 13)]
        self.get.return_value = httpx.Response(200, json=rows)
        result = ask_agent("List all open issues", self.store, REPO)
        self.assertIn("Partial details: showing 10", result["final_answer"])
        self.assertIn("Open issues: 12", result["final_answer"])

    def test_complex_question_keeps_planner_control(self):
        self.send.side_effect = [plan(), SimpleNamespace(text="Background [S1]")]
        result = ask_agent("Which open issues could delay milestones and why?", self.store, REPO)
        self.get.assert_not_called()
        self.assertEqual(result["retrieval_count"], 1)
