import json
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from backend.demo_chat import chat, command
from backend.memory.rewrite import Clarification, rewrite, summarize
from backend.memory.store import MemoryStore
from backend.rag.generator import generate


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "memory.sqlite3"

    def open(self, repo="Org/Demo", session="first", window=6):
        return MemoryStore(repo, session, window=window, path=self.path)

    def test_restart_and_scopes(self):
        with closing(self.open()) as memory:
            memory.remember(*summarize("B-21 status?"))
            command(memory, "/set detail concise")
        with closing(self.open("org/demo")) as same:
            self.assertEqual(rewrite("Is it still open?", same.history()), "Is B-21 still open?")
            self.assertEqual(command(same, "/get detail"), "concise")
        with closing(self.open(session="second")) as other:
            self.assertEqual(other.history(), [])
            self.assertEqual(command(other, "/prefs"), "detail = concise")
        with closing(self.open(repo="org/another")) as other:
            self.assertEqual(other.history(), [])
            self.assertEqual(other.preferences(), {})

    def test_forget_and_clear_are_independent(self):
        with closing(self.open()) as memory, closing(self.open(session="second")) as second:
            for db in (memory, second):
                db.remember("status", ["#5"])
            command(memory, "/set sources compact")
            command(memory, "/clear")
            self.assertEqual(memory.history(), [])
            self.assertEqual(len(second.history()), 1)
            self.assertEqual(command(memory, "/get sources"), "compact")
            command(second, "/forget sources")
        with closing(self.open()) as reopened:
            self.assertEqual(reopened.preferences(), {})

    def test_window_prunes_on_disk(self):
        with closing(self.open(window=2)) as memory:
            for i in range(1, 5):
                memory.remember("status", [f"#{i}"])
            self.assertEqual(len(memory.history()), 2)
        with closing(self.open(window=1)) as memory:
            self.assertEqual(memory.history(), [("status", ["#4"])])
        with closing(self.open()) as memory:
            self.assertEqual(len(memory.history()), 1)
            with self.assertRaises(ValueError):
                memory.remember("status", ["#1"] * 9)
        for size in (0, -1, 51):
            with self.assertRaises(ValueError):
                self.open(window=size)

    def test_rewrite_ambiguity_and_overrides(self):
        history = [summarize("B-21 status?")]
        self.assertEqual(rewrite("Who owns it?", history), "Who owns B-21?")
        self.assertEqual(rewrite("What about B-17?", history), "What is the current status of B-17?")
        self.assertEqual(rewrite("Is #4 closed?", history), "Is #4 closed?")
        self.assertEqual(rewrite("List all open issues and milestones", history),
                         "List all open issues and milestones")
        for previous in ([], [summarize("B-17 and B-21?")],
                         history + [summarize("List all currently open GitHub issues")]):
            with self.assertRaises(Clarification):
                rewrite("Is it closed?", previous)

    @patch("backend.memory.service.ask_agent")
    def test_fresh_lookup_and_no_raw_storage(self, agent):
        agent.side_effect = [
            {"final_answer": "open private-answer", "evidence": [{"text": "/set detail detailed"}]},
            {"final_answer": "closed", "evidence": []},
        ]
        with closing(self.open()) as memory:
            command(memory, "/set detail concise")
            chat(memory, None, "private-question B-21 status?", "mcp")
            _, answer = chat(memory, None, "Is it still open?", "mcp")
            self.assertEqual(answer["final_answer"], "closed")
            agent.assert_called_with("Is B-21 still open?", None, "org/demo", mode="mcp", detail="concise")
            self.assertEqual(memory.preferences(), {"detail": "concise"})
            with self.assertRaises(ValueError):
                command(memory, "/set detail private-credential")
            with self.assertRaises(ValueError):
                chat(memory, None, "token=private-credential", "direct")
            self.assertEqual(agent.call_count, 2)
        data = self.path.read_bytes()
        for marker in (b"private-", b"/set", b"closed", b"first"):
            self.assertNotIn(marker, data)

    @patch("backend.rag.generator.request_text")
    def test_style_separate_from_evidence(self, send):
        generate("Status?", [{"id": "S1", "text": "Status"}], detail="concise")
        payload, config = send.call_args.args
        self.assertIn("concise", config.system_instruction)
        self.assertNotIn("concise", payload)
        self.assertEqual(json.loads(payload)["allowed_ids"], ["S1"])

    def test_repeated_list_keeps_required_routing(self):
        from backend.agent.graph import required_lists
        turns = [summarize("List all currently open GitHub issues and milestones")]
        self.assertEqual(required_lists(rewrite("Show them again", turns)), ["issue", "milestone"])
        with self.assertRaises(Clarification):
            rewrite("List them", [])
        self.assertEqual(rewrite("When is it due?", [summarize("Project rollout?")]),
                         "When is rollout due?")
