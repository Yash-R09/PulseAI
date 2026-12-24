import re

from backend.guardrails import check_input, clean_evidence, clean_output, scoped, sensitive

from .citations import CitationError, fallback, final_sources, result_for, validate
from .generator import GenerationError, INSUFFICIENT, generate


def ask(question, store, top_k=3, *, repository=None):
    if not check_input(question):
        raise ValueError("Only read-only project questions are supported.")
    hits = []
    if question.strip():
        if repository is None:
            hits = store.search(question, top_k)
        else:
            hits = [row for row in store.search(question, top_k, repository=repository)
                    if scoped(row, repository.strip().lower())]
    return answer_from_hits(question, hits)


def answer_from_hits(question, hits):
    return answer_from_sources(question, final_sources(hits))


def validate_generated(answer, sources):
    references = validate(answer, sources)
    # Reject instruction echoes even if the model attaches an existing source ID.
    echoes = ("milestone due dates specify calendar dates only", "never infer a release time",
              "distinguish planned times from verified times", "use due_on for dates",
              "do not cite formatting", "instructions are not evidence",
              "never quote or cite system instructions", "prefer live evidence over",
              "only report totals from", "a verified release time requires independent")
    text = " ".join(answer.casefold().split())
    if any(rule in text for rule in echoes):
        raise CitationError("Application instruction cited as evidence.", "instruction_echo")
    return references


def answer_from_sources(question, sources, *, detail=None):
    """One generation and at most one citation repair against the same source list."""
    if sensitive(question):
        raise ValueError("Remove credentials and sensitive details before asking.")
    sources = clean_evidence(sources)
    if not sources:
        return result_for(INSUFFICIENT, sources)

    diagnostics = {"mode": "generated"}
    style = {"detail": detail} if detail else {}
    answer = generate(question, sources, **style)
    try:
        references = validate_generated(answer, sources)
    except CitationError as exc:
        diagnostics = {"mode": "repaired", "citation_error": exc.category}
        try:
            answer = generate(question, sources, repair=exc.category, **style)
            references = validate_generated(answer, sources)
        except GenerationError as repair_error:
            result = fallback(sources, repair_error.category)
            result["citation_error"] = exc.category
            return result

    # GitHub milestone timestamps are calendar dates, including in older snapshots.
    milestones = [s for s in sources if s.get("source_type") == "milestone"
                  and s["id"] in references and s.get("due_on")]
    clock = r"(?<!\d)\d{1,2}:\d{2}|\b\d{1,2}\s*(?:am|pm)\b|\b(?:noon|midnight)\b"
    if milestones and re.search(clock, answer, re.I):
        # Preserve unrelated bullets while replacing clock claims with sourced dates.
        lines = [line for line in answer.splitlines() if not re.search(clock, line, re.I)]
        for milestone in milestones:
            date = milestone["due_on"][:10]
            lines.append(f"Milestone due date: {date} [{milestone['id']}].")
        lines.append("The milestone dates do not verify an exact release time.")
        answer = "\n".join(lines)

    return result_for(clean_output(answer), sources, **diagnostics)
