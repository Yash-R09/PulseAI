"""Shared conversation turn for the CLI and local API."""
from backend.guardrails import sensitive
from backend.observability import decision, observe

from backend.agent.graph import ask_agent
from backend.memory.rewrite import rewrite, summarize


@observe
def reject_sensitive():
    # Record only the reason when screening fails before conversational rewriting.
    decision("input", "blocked", "sensitive_input")
    raise ValueError("Remove credentials and sensitive details before asking.")


def chat(memory, store, question, mode):
    if sensitive(question):
        reject_sensitive()
    resolved = rewrite(question, memory.history())
    result = ask_agent(resolved, store, memory.repository, mode=mode,
                       detail=memory.preferences().get("detail"))
    if not result.get("blocked"):
        memory.remember(*summarize(resolved))
    return resolved, result
