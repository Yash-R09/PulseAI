import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

from backend.rag.retriever import Retriever
from backend.rag.vector_store import VectorStore


class VectorStoreTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name)
        self.db = path / "db"
        (path / "notes.md").write_text("release staging")
        vectors = np.array([[2., 0.], [0., 1.]])
        with patch("backend.rag.retriever.embed_texts", return_value=vectors):
            self.index = Retriever(path, chunk_size=1, overlap=0)
        self.store = VectorStore(self.db)
        self.addCleanup(lambda: self.store.close())
        self.store.upsert(self.index)

    def test_upsert_updates_without_duplicates(self):
        self.index.chunks[0]["text"] = "launch"
        self.store.upsert(self.index)
        self.assertEqual(self.store.collection.count(), 2)
        row = self.store.collection.get(ids=["notes.md#1"])
        self.assertEqual(row["documents"], ["launch"])

    def test_metadata(self):
        row = self.store.collection.get(ids=["notes.md#2"])
        self.assertEqual(row["metadatas"][0]["source"], "notes.md")
        self.assertEqual(row["documents"], ["staging"])

    @patch("backend.rag.vector_store.embed_texts")
    def test_reopen_and_search(self, embed):
        self.store.close()
        self.store = VectorStore(self.db)
        embed.assert_not_called()
        embed.return_value = np.array([[3., 0.]])
        hits = self.store.search("when", top_k=1)
        embed.assert_called_once_with(["when"])
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["chunk_id"], "notes.md#1")
        self.assertAlmostEqual(hits[0]["score"], 1., places=5)
