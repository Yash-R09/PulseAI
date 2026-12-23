"""Shared conversation turn for the CLI and local API."""
import re

from backend.agent.graph import ask_agent
from backend.memory.rewrite import rewrite, summarize


CREDENTIAL = re.compile(r"(?i)gh[pousr]_|github_pat_|AIza|bearer\s|(?:password|token|api[_ -]?key)\s*[:=]|PRIVATE KEY")


def chat(memory, store, question, mode):
    if CREDENTIAL.search(question):
        raise ValueError("Remove credentials before asking a question.")
    resolved = rewrite(question, memory.history())
    result = ask_agent(resolved, store, memory.repository, mode=mode,
                       detail=memory.preferences().get("detail"))
    memory.remember(*summarize(resolved))
    return resolved, result
