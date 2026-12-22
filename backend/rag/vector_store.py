import chromadb

from .embeddings import embed_texts
from .retriever import DOCUMENTS, Retriever


class VectorStore:
    collection_name = "beacon_minilm_v1"

    def __init__(self, path=DOCUMENTS.parent / "chroma"):
        self.client = chromadb.PersistentClient(path=str(path))
        self.collection = self.client.get_or_create_collection(
            name=self.collection_name,
            embedding_function=None,
            configuration={"hnsw": {"space": "cosine"}},
        )

    def upsert(self, index: Retriever):
        """Reuse the vectors already computed by the in-memory index."""
        if not index.chunks:
            return
        self.collection.upsert(
            ids=[chunk["chunk_id"] for chunk in index.chunks],
            documents=[chunk["text"] for chunk in index.chunks],
            metadatas=[{"source": chunk["source"]} for chunk in index.chunks],
            embeddings=index.embeddings.tolist(),
        )

    def search(self, query: str, top_k: int = 3) -> list[dict]:
        return self._search(query, top_k, where=None)

    def _search(self, query, top_k, where):
        if type(top_k) is not int or top_k < 1:
            raise ValueError("top_k must be a positive integer")
        count = self.collection.count()
        if not query.strip() or not count:
            return []

        if where and not self.collection.get(where=where, limit=1, include=[])["ids"]:
            return []
        result = self.collection.query(
            where=where,
            query_embeddings=embed_texts([query]).tolist(),
            n_results=min(top_k, count),
            include=["documents", "metadatas", "distances"],
        )
        # Chroma groups results by query. We sent one query.
        hits = []
        for i, chunk_id in enumerate(result["ids"][0]):
            hits.append({
                "chunk_id": chunk_id,
                "text": result["documents"][0][i],
                **result["metadatas"][0][i],
                "score": 1 - result["distances"][0][i],
            })
        return hits

    def close(self):
        self.client.close()
