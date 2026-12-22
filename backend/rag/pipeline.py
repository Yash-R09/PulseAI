import re

from .generator import GenerationError, INSUFFICIENT, generate


def ask(question, store, top_k=3, *, repository=None):
    hits = []
    if question.strip():
        if repository is None:
            hits = store.search(question, top_k)
        else:
            hits = store.search(question, top_k, repository=repository)
    return answer_from_hits(question, hits)


def answer_from_hits(question, hits):
    """Generate and validate once, without another retrieval."""
    sources = [{**hit, "id": f"S{i}"} for i, hit in enumerate(hits, 1)]
    if not sources:
        return {"answer": INSUFFICIENT, "sources": [], "citations": []}

    answer = generate(question, sources)
    references = re.findall(r"\[(S[1-9][0-9]*)\]", answer)
    remaining = re.sub(r"\[S[1-9][0-9]*\]", "", answer)
    valid_ids = {s["id"] for s in sources}
    if "[" in remaining or "]" in remaining or not set(references) <= valid_ids:
        raise GenerationError("Gemini returned an unknown or malformed citation.")
    if not references and answer != INSUFFICIENT:
        raise GenerationError("Gemini returned an answer without citations.")

    # ID membership alone cannot verify whether a claim is true.
    return {"answer": answer, "sources": sources, "citations": list(dict.fromkeys(references))}
