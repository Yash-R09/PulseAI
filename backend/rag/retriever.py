from pathlib import Path

from .chunking import chunk_text
from .embeddings import cosine_similarity, embed_texts

DOCUMENTS = Path(__file__).resolve().parents[1] / "data" / "documents"


class Retriever:
    def __init__(self, directory: Path = DOCUMENTS, chunk_size=80, overlap=15):
        """Build a new in-memory index from Markdown files."""
        self.chunks = []
        for path in sorted(Path(directory).glob("*.md")):
            document = path.read_text(encoding="utf-8")
            for number, text in enumerate(chunk_text(document, chunk_size, overlap), 1):
                self.chunks.append({
                    "text": text,
                    "source": path.name,
                    "chunk_id": f"{path.name}#{number}",
                })

        self.embeddings = embed_texts([chunk["text"] for chunk in self.chunks])

    def search(self, query: str, top_k: int = 3) -> list[dict]:
        if type(top_k) is not int or top_k < 1:
            raise ValueError("top_k must be a positive integer")
        if not query.strip() or not self.chunks:
            return []

        query_vector = embed_texts([query])[0]
        results = []
        for chunk, vector in zip(self.chunks, self.embeddings):
            score = cosine_similarity(query_vector, vector)
            results.append({**chunk, "score": score})

        results.sort(key=lambda result: result["score"], reverse=True)
        return results[:top_k]
