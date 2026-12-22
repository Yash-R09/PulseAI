import unittest
from contextlib import closing
from datetime import datetime
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

from backend.connectors.github import Snapshot
from backend.demo_sync import issue
from backend.ingestion.sync import GitHubStore, sync_snapshot
from backend.rag.generator import INSUFFICIENT
from backend.rag.pipeline import ask
from backend.rag.vector_store import VectorStore
from scripts import setup_beacon as setup


class GitHubRagTests(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(TemporaryDirectory())
        self.store = self.enterContext(closing(GitHubStore(self.folder)))
        self.generate = self.enterContext(patch("backend.rag.pipeline.generate", return_value="Answer [S1]"))
        self.query = self.enterContext(patch("backend.rag.vector_store.embed_texts",
                                             return_value=np.array([[1., 0.]])))
        # The other repository is a better vector match.
        for repo, vector in [("a/demo", [1., 1.]), ("b/demo", [1., 0.])]:
            record = issue(7, repo)
            record["url"] = f"https://github.com/{repo}/issues/7"
            with patch("backend.ingestion.sync.embed_texts", return_value=np.array([vector])):
                sync_snapshot(self.store, Snapshot(repo, "issue", [record]))

    def test_scope_before_ranking_and_citation(self):
        result = ask("release", self.store, 1, repository="A/Demo")
        hit, = result["sources"]
        self.assertEqual(result["citations"], [hit["id"]])
        self.assertEqual(hit["url"], "https://github.com/a/demo/issues/7")
        self.assertEqual(hit["source_type"], "issue")
        self.assertEqual(hit["title"], "a/demo")
        self.assertIsNotNone(datetime.fromisoformat(hit["synced_at"]).tzinfo)
        self.assertEqual(self.generate.call_args.args[1], [hit])
        self.assertEqual(len(self.store.search("release", repository="a/demo")), 1)

    def test_no_scope_or_missing_repository(self):
        with self.assertRaises(TypeError):
            self.store.search("release")
        with self.assertRaises(ValueError):
            self.store.search("release", repository="")
        result = ask("release", self.store, repository="missing/demo")
        self.assertEqual(result, {"answer": INSUFFICIENT, "sources": [], "citations": []})
        self.generate.assert_not_called()
        self.query.assert_not_called()

    def test_insufficient_evidence(self):
        self.generate.return_value = INSUFFICIENT
        result = ask("Budget?", self.store, repository="b/demo")
        self.assertEqual(result["citations"], [])
        self.assertEqual(result["answer"], INSUFFICIENT)

    def test_static_baseline(self):
        with closing(VectorStore(self.folder)) as static:
            static.collection.upsert(ids=["file.md#1"], embeddings=[[1., 0.]],
                                     documents=["local"], metadatas=[{"source": "file.md"}])
            hit, = ask("release", static)["sources"]
            self.assertEqual(hit["source"], "file.md")
            self.assertNotIn("repository", hit)


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.api = self.enterContext(patch.object(setup, "api"))
        self.enterContext(patch("builtins.print"))
        self.enterContext(patch("sys.argv", ["setup", "--apply"]))
        self.confirm = self.enterContext(patch("builtins.input", return_value=setup.REPO))

    def test_dry_run(self):
        with patch("sys.argv", ["setup", "--dry-run"]):
            setup.main()
        self.api.assert_not_called()

    def test_confirmation_required(self):
        self.api.side_effect = [{"login": "Yash-R09"}, None]
        self.confirm.return_value = "no"
        with self.assertRaises(SystemExit):
            setup.main()
        self.assertEqual(self.api.call_count, 2)

    def test_existing_titles_are_skipped(self):
        milestones = [{"number": i, "title": t} for i, t in enumerate(setup.MILESTONES)]
        issues = [{"number": i, "title": t.upper()} for i, (t, _, _) in enumerate(setup.ISSUES)]
        self.api.side_effect = [{"login": "Yash-R09"}, {"full_name": setup.REPO, "visibility": "private"},
                                [milestones], [issues[:2], issues[2:]]]
        setup.main()
        self.assertTrue(all(len(c.args) == 1 for c in self.api.call_args_list))
