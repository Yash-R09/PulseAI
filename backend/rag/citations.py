"""Request-local evidence selection, numbering and strict citation checks."""
import re

from .generator import GenerationError, INSUFFICIENT

CITATION = re.compile(r"\[(S[1-9][0-9]*)\]")


class CitationError(GenerationError):
    pass


def prefer_live(hits):
    """Replace a snapshot only if the same repository has a live observation."""
    def identities(hit):
        repo = hit.get("repository")
        if hit.get("source_id"):
            yield repo, "id", hit["source_id"]
        if hit.get("url"):
            yield repo, "url", hit["url"].casefold()
        if hit.get("number"):
            yield repo, hit.get("source_type"), hit["number"]

    live = {key for hit in hits if hit.get("origin") == "live" for key in identities(hit)}
    return [hit for hit in hits if hit.get("origin") == "live" or live.isdisjoint(identities(hit))]


def final_sources(hits):
    """Keep distinct chunks, discard stale IDs and number only surviving evidence."""
    unique = {}
    for hit in prefer_live(hits):
        key = (hit.get("repository"), hit["chunk_id"])
        unique[key] = hit
    return [{**hit, "id": f"S{i}"} for i, hit in enumerate(unique.values(), 1)]


def validate(answer, sources):
    references = CITATION.findall(answer)
    remaining = CITATION.sub("", answer)
    if "[" in remaining or "]" in remaining:
        raise CitationError("Malformed citation syntax.", "malformed_citation")
    if not set(references) <= {s["id"] for s in sources}:
        raise CitationError("Citation outside the evidence set.", "unknown_citation")
    if not references and answer != INSUFFICIENT:
        raise CitationError("No citations supplied.", "missing_citation")
    if references and not any(char.isalnum() for char in remaining):
        raise CitationError("Citations supplied without an answer.", "missing_answer")
    return list(dict.fromkeys(references))


def result_for(answer, sources, **diagnostics):
    return {"answer": answer, "sources": sources,
            "citations": validate(answer, sources), **diagnostics}


def label(text):
    # Source text is untrusted. Only application code may add citation brackets.
    return " ".join(text.split()).replace("[", "(").replace("]", ")")


def fallback(sources, reason):
    lines = ["Citation repair failed. Review these retrieved records directly:"]
    for source in sources:
        title = source.get("title") or source.get("source") or source["chunk_id"]
        description = label(title)
        if source.get("source_type") == "issue" and source.get("number"):
            description = f"#{source['number']} {description}"
        if source.get("status") in ("open", "closed"):
            description += f" ({source.get('origin', 'snapshot')}, {source['status']})"
        if source.get("due_on"):
            description += f" due {source['due_on'][:10]}"
        lines.append(f"- {description} [{source['id']}]")
    return result_for("\n".join(lines), sources, mode="fallback", repair_failure=reason)
