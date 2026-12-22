import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch, call

import numpy as np

from backend.rag.chunking import chunk_text
from backend.rag.retriever import Retriever


class ChunkTests(unittest.TestCase):
    def test_default_overlap(self):
        words = [str(i) for i in range(145)]
        chunks = chunk_text(" ".join(words))
        self.assertEqual(len(chunks), 2)
        self.assertEqual(chunks[0].split(), words[:80])
        self.assertEqual(chunks[1].split(), words[65:])

    def test_partial_chunk(self):
        self.assertEqual(chunk_text("a b c d", 3, 1), ["a b c", "c d"])
        self.assertEqual(chunk_text("a b c", 2, 0), ["a b", "c"])

    def test_empty(self):
        self.assertEqual(chunk_text(" \n "), [])

    def test_validation(self):
        for size, overlap in [(0, 0), (2, -1), (2, 2), (2, 3)]:
            with self.assertRaises(ValueError):
                chunk_text("hello", size, overlap)
        with self.assertRaises(TypeError):
            chunk_text("hello", 2.5, 1)
        with self.assertRaises(TypeError):
            chunk_text(None)


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)

    def test_empty_index(self):
        (self.path / "empty.md").write_text(" ")
        self.assertEqual(Retriever(self.path).search("release"), [])

    @patch("backend.rag.retriever.embed_texts")
    def test_ranking_and_reuse(self, embed):
        (self.path / "a.md").write_text("alpha beta")
        (self.path / "b.md").write_text("gamma")
        embed.side_effect = [
            np.array([[0, 1], [1, 0], [-1, 0]]),
            np.array([[1, 0]]),
            np.array([[0, 1]]),
        ]
        index = Retriever(self.path, chunk_size=1, overlap=0)
        self.assertEqual(index.search(" "), [])
        with self.assertRaises(ValueError):
            index.search("first", 0)
        self.assertEqual(index.search("first", 1), [
            {"source": "a.md", "chunk_id": "a.md#2", "text": "beta", "score": 1.0}
        ])
        hits = index.search("second", 10)
        self.assertEqual([h["text"] for h in hits], ["alpha", "beta", "gamma"])
        self.assertEqual(embed.call_args_list, [
            call(["alpha", "beta", "gamma"]), call(["first"]), call(["second"])
        ])
