"""Exercise the real graph and Beacon fixture with a planner that stops early."""
import unittest
from unittest.mock import Mock, patch

import httpx

from backend.agent.graph import Plan, ask_agent
from backend.connectors.github import normalize
from backend.ingestion.sync import document
from backend.rag.citations import validate
from backend.rag.generator import INSUFFICIENT
from scripts.setup_beacon import ISSUES, MILESTONES, REPO


class CoverageTests(unittest.TestCase):
    def setUp(self):
        self.issues = [
            dict(id=i, number=i, title=title, body=body, state="closed" if i == 4 else "open",
                 html_url=f"https://github.com/{REPO}/issues/{i}")
            for i, (title, body, _) in enumerate(ISSUES, 1)]
        self.dates = [
            dict(id=i, number=i, title=title, description=body, state="open",
                 due_on=f"2027-01-{day}T00:00:00Z", html_url=f"https://github.com/{REPO}/milestone/{i}")
            for i, (title, (day, body)) in enumerate(MILESTONES.items(), 1)]
        self.store = Mock()
        self.store.search.return_value = []
        self.enterContext(patch("backend.agent.graph.plan_searches", return_value=Plan(missing_evidence=[], calls=[])))
        self.generate = self.enterContext(patch("backend.rag.pipeline.generate", return_value=INSUFFICIENT))
        self.get = self.enterContext(patch("backend.connectors.github.httpx.get"))
        self.get.side_effect = lambda url, **kw: httpx.Response(
            200, json=self.dates if url.endswith("/milestones") else self.issues)

    def ask(self, question):
        result = ask_agent(question, self.store, REPO)
        self.assertLessEqual(result["retrieval_count"], 5)
        self.assertLessEqual(result["rounds"], 2)
        if result["citations"]:
            self.assertEqual(validate(result["final_answer"], result["evidence"]), result["citations"])
        return result

    def test_requirements_beyond_top_three(self):
        rows = []
        for issue in reversed(self.issues):
            record = normalize("issue", issue)
            rows.append(dict(record, repository=REPO.lower(), chunk_id=str(issue["id"]), text=document(record)))
        self.store.search.side_effect = lambda q, k, **kw: rows[:k]
        self.generate.return_value = "Release depends on approval [S1]."
        result = self.ask("What are the release requirements for Project Beacon?")
        for title, body, _ in ISSUES[:3]:
            self.assertIn(title, result["final_answer"])
            self.assertIn(body, result["final_answer"])
        self.assertEqual(result["retrieval_count"], 1)

    def test_status_and_owner_must_come_from_current_issue(self):
        self.store.search.return_value = [dict(repository=REPO.lower(), chunk_id="old",
            text="B-21 closed. Former owner", source_type="issue", number=5)]
        self.generate.return_value = "Issue #5 [S1]."
        result = self.ask("What is B-21's current status and who owns the fix?")
        self.assertIn("open [S1]", result["final_answer"])
        self.assertIn("Dev owns", result["final_answer"])
        self.assertNotIn("Former owner", str(self.generate.call_args))
        self.assertEqual(result["retrieval_count"], 2)
        self.issues[4]["assignees"] = [{"login": "new-owner"}]
        self.assertIn("@new-owner", self.ask("Who is assigned to B-21 and is it open?")["final_answer"])

    def test_failed_owner_lookup_excludes_snapshot(self):
        self.store.search.return_value = [dict(repository=REPO.lower(), chunk_id="old", text="Former owner")]
        self.get.side_effect = httpx.ReadTimeout("private")
        result = self.ask("Who owns B-21 and what is its status?")
        self.assertIn("unavailable", result["final_answer"])
        self.assertEqual(result["evidence"], [])
        self.generate.assert_not_called()

    def test_readiness_includes_closed_blocker_and_qa_condition(self):
        def date_only(question, sources, **kwargs):
            row = next(s for s in sources if s.get("due_on") == "2027-01-15")
            return f"Rollout is planned for 2027-01-15 [{row['id']}]."
        self.generate.side_effect = date_only
        result = self.ask("Is production ready? List milestones, blockers, QA impact and deadlines.")
        answer = result["final_answer"]
        for expected in ["B-17", "B-21", "closed", "open", "QA approval requires", "2027-01-14",
                         "2027-01-15", "readiness"]:
            self.assertIn(expected, answer)
        self.assertNotIn("00:00", answer)
        self.assertEqual(result["retrieval_count"], 4)
        self.generate.assert_called_once()

    def test_missing_qa_evidence_does_not_hide_deadlines(self):
        self.dates = [dict(self.dates[-1], description="")]
        self.issues = []
        result = self.ask("List milestones, deadlines, release blockers and QA impact.")
        self.assertIn("QA impact unavailable", result["final_answer"])
        self.assertIn("blockers could not be verified", result["final_answer"])
        self.assertIn("2027-01-15", result["final_answer"])

    def test_empty_live_scan_names_missing_aspects(self):
        self.issues = self.dates = []
        result = self.ask("Is the release ready? Explain blockers, QA and deadlines.")
        for topic in ("blockers", "QA", "deadlines", "readiness", "unavailable"):
            self.assertIn(topic, result["final_answer"])
        self.assertEqual(result["citations"], [])

    def test_no_owner_does_not_hide_current_status(self):
        self.issues[4]["body"] = "No repeat benchmark yet."
        result = self.ask("Who owns B-21? Is it still open?")
        self.assertIn("Ownership unavailable", result["final_answer"])
        self.assertIn("open [S1]", result["final_answer"])
