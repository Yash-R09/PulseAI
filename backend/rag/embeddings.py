from functools import lru_cache

import numpy as np
from sentence_transformers import SentenceTransformer


@lru_cache(maxsize=1)
def load_model():
    """Load the model once, when the first batch arrives."""
    return SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")


def embed_texts(texts: list[str]) -> np.ndarray:
    """Return one 384-dimensional row per input string."""
    if not texts:
        return np.empty((0, 384), dtype=np.float32)
    return load_model().encode(texts, convert_to_numpy=True)


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """Return 0 when either vector has no direction."""
    length_a = np.linalg.norm(a)
    length_b = np.linalg.norm(b)
    if length_a == 0 or length_b == 0:
        return 0.0
    return float(np.dot(a, b) / (length_a * length_b))
