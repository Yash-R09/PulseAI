def chunk_text(text: str, chunk_size: int = 80, overlap: int = 15) -> list[str]:
    """Split on whitespace and keep the last partial chunk."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if type(chunk_size) is not int or type(overlap) is not int:
        raise TypeError("chunk_size and overlap must be integers")
    if chunk_size <= 0 or not 0 <= overlap < chunk_size:
        raise ValueError("Expected chunk_size > 0 and 0 <= overlap < chunk_size")

    words = text.split()
    chunks = []
    step = chunk_size - overlap
    for start in range(0, len(words), step):
        end = start + chunk_size
        chunks.append(" ".join(words[start:end]))
        if end >= len(words):
            break
    return chunks
