import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
import numpy as np

from backend.connectors.github import GitHubConnector, GitHubError, Snapshot
from backend.demo_sync import issue
from backend.ingestion.sync import GitHubStore, sync_repository, sync_snapshot
from backend.rag.vector_store import VectorStore


class SyncTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = folder.name
        self.store = GitHubStore(self.path)
        self.addCleanup(lambda: self.store.close())
        self.embed = self.enterContext(patch("backend.ingestion.sync.embed_texts"))
        self.embed.side_effect = lambda texts: np.ones((len(texts), 3))
        self.item = issue(1, "CSV")

    def sync(self, records, complete=True, repo="a/b", kind="issue"):
        return sync_snapshot(self.store, Snapshot(repo, kind, records, complete))

    def test_reopen_duplicate_and_metadata(self):
        self.sync([self.item])
        self.store.close()
        self.store = GitHubStore(self.path)
        self.embed.reset_mock()
        self.assertEqual(self.sync([self.item, self.item], repo="A/B")["skipped"], 1)
        self.sync([dict(self.item, updated_at="2026-12-22")])
        self.embed.assert_not_called()
        meta, = self.store.collection.get()["metadatas"]
        self.assertEqual(meta["updated_at"], "2026-12-22")
        self.assertEqual(meta["url"], self.item["url"])
        self.assertEqual(meta["repository"], "a/b")

    def test_shorten_and_reuse(self):
        self.sync([issue(1, "CSV", "test " * 110)])
        self.assertEqual(self.sync([issue(1, "CSV", "test " * 105)])["embeddings"], 1)
        result = self.sync([dict(self.item, status="closed")])
        self.assertEqual(result["updated"], 1)
        self.assertEqual(self.store.collection.count(), 1)
        self.assertIn("closed", self.store.collection.get()["documents"][0])

    def test_scope_and_baseline(self):
        self.sync([self.item])
        self.sync([self.item], repo="other/b")
        self.sync([dict(self.item, source_type="milestone", source_id="github:milestone:1")],
                  kind="milestone")
        self.assertEqual(self.sync([])["deleted"], 1)
        self.assertEqual(self.store.collection.count(), 2)
        baseline = VectorStore(self.path)
        try:
            self.assertEqual(baseline.collection.count(), 0)
        finally:
            baseline.close()

    @patch("backend.connectors.github.httpx.get")
    def test_capped_page_only_contains_pull_requests(self, get):
        self.sync([self.item])
        get.return_value = httpx.Response(200, json=[{"pull_request": {}}],
                                          headers={"Link": '<https://example.org>; rel="next"'})
        snap = GitHubConnector("a", "b", max_pages=1).snapshot("issue")
        self.assertFalse(snap.complete)
        self.assertEqual(sync_snapshot(self.store, snap)["deleted"], 0)
        self.assertEqual(self.store.collection.count(), 1)

    @patch("backend.connectors.github.httpx.get")
    def test_later_endpoint_failure_prevents_deletion(self, get):
        self.sync([self.item])
        get.side_effect = [httpx.Response(200, json=[]), httpx.Response(403)]
        with self.assertRaises(GitHubError):
            sync_repository(self.store, GitHubConnector("a", "b"))
        self.assertEqual(self.store.collection.count(), 1)

    def test_failed_embedding_preserves_old_data(self):
        self.sync([self.item, issue(2, "Keep")])
        self.embed.side_effect = RuntimeError("offline")
        with self.assertRaises(RuntimeError):
            self.sync([issue(1, "Changed")])
        self.assertEqual(self.store.collection.count(), 2)

    @patch("backend.connectors.github.httpx.get")
    def test_complete_pagination_and_deletion(self, get):
        self.sync([self.item])
        get.side_effect = [
            httpx.Response(200, json=[{"pull_request": {}}],
                           headers={"Link": '<https://example.org/2>; rel="next"'}),
            httpx.Response(200, json=[{"pull_request": {}}],
                           headers={"Link": '<https://example.org/1>; rel="prev"'}),
        ]
        snapshot = GitHubConnector("a", "b", per_page=1, max_pages=2).snapshot("issue")
        self.assertTrue(snapshot.complete)
        self.assertEqual(sync_snapshot(self.store, snapshot)["deleted"], 1)
