import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from backend.agent.graph import ask_agent
from backend.rag.generator import GenerationError, INSUFFICIENT


def response(text):
    return SimpleNamespace(text=text)


def plan(*queries):
    return response(json.dumps({"missing_evidence": ["date"] if queries else [],
                                "calls": [{"name": "semantic_search", "arguments": {"query": q}} for q in queries]}))


def hit(key):
    return {"repository": "org/demo", "chunk_id": key, "text": "QA",
            "url": f"https://github.com/org/demo/issues/{key}"}


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.store = Mock()
        self.store.search.return_value = [hit("1")]
        self.enterContext(patch("backend.rag.generator.settings", return_value=("mock", "unit")))
        client = self.enterContext(patch("backend.rag.generator.genai.Client"))
        self.send = client.return_value.__enter__.return_value.models.generate_content

    def run_agent(self, *messages):
        self.send.side_effect = messages
        return ask_agent("Release?", self.store, "Org/Demo")

    def test_sufficient(self):
        result = self.run_agent(plan(), response("QA [S1]"))
        self.assertEqual([t["node"] for t in result["trace"]], ["initial", "plan", "generate"])
        self.assertEqual(result["retrieval_count"], 1)
        config = self.send.call_args_list[0].kwargs["config"]
        self.assertEqual(config.response_mime_type, "application/json")
        self.assertIn("calls", config.response_json_schema["properties"])

    def test_both_limits(self):
        result = self.run_agent(plan("A", "B", "extra"), plan("C", "D", "extra"),
                                response("QA [S1]"))
        self.assertEqual(result["follow_up_queries"], ["A", "B", "C", "D"])
        self.assertEqual(result["rounds"], 2)
        self.assertEqual(result["retrieval_count"], 5)
        self.assertEqual(self.store.search.call_count, 5)
        self.assertEqual(len(result["evidence"]), 1)
        self.assertTrue(all(t["ms"] >= 0 for t in result["trace"]))
        self.assertEqual(sum(len(t.get("calls", [])) for t in result["trace"]), 5)

    def test_round_limit_with_budget_left(self):
        result = self.run_agent(plan("date"), plan("QA"), response("QA [S1]"))
        self.assertEqual(result["retrieval_count"], 3)
        self.assertEqual(result["rounds"], 2)

    def test_scope_duplicates_and_citations(self):
        other = dict(hit("9"), repository="other/demo", text="OUT_OF_SCOPE")
        self.store.search.side_effect = [[hit("1")], [hit("1"), other, hit("2")]]
        result = self.run_agent(plan(" RELEASE ", "QA date", "qa   DATE?"),
                                plan("QA date."), response("Jan [S2]"))
        self.assertEqual(result["follow_up_queries"], ["QA date"])
        self.assertEqual(result["citations"], ["S2"])
        self.assertEqual(result["evidence"][1]["url"], hit("2")["url"])
        for call in self.store.search.call_args_list:
            self.assertEqual(call.kwargs["repository"], "org/demo")
        for call in self.send.call_args_list:
            self.assertNotIn("OUT_OF_SCOPE", call.kwargs["contents"])

    def test_planner_failure(self):
        for failure in (TimeoutError("private detail"), response("bad json"),
                        response('{"queries": ["private detail"]}')):
            result = self.run_agent(failure, response("QA [S1]"))
            self.assertEqual(result["final_answer"], "QA [S1]")
            self.assertEqual(result["trace"][1]["outcome"], "planner_failed")
            self.assertNotIn("private detail", str(result["trace"]))

    def test_empty(self):
        self.store.search.return_value = []
        self.assertEqual(self.run_agent()["final_answer"], INSUFFICIENT)
        self.send.assert_not_called()

    def test_generation_timeout(self):
        with self.assertRaises(GenerationError):
            self.run_agent(plan(), TimeoutError())

    def test_fabricated_citations_trigger_one_repair_then_fallback(self):
        result = self.run_agent(plan(), response("Made up [S99]"), response("Still wrong [S2]"))
        self.assertEqual(self.send.call_count, 3)
        self.assertEqual(result["retrieval_count"], 1)
        self.assertEqual(result["trace"][-1]["mode"], "fallback")
        self.assertEqual(result["citations"], ["S1"])
        self.assertNotIn("Made up", result["final_answer"])
        self.assertNotIn("[S2]", result["final_answer"])
