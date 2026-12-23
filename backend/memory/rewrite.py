"""Resolve follow-ups without sending past messages or prior answers to the model."""
import re

from backend.memory.store import MAX_ENTITIES

REFERENCE = re.compile(r"(?<![\w-])(?:[A-Za-z][A-Za-z0-9]{0,19}-[0-9]{1,10}|#[1-9][0-9]{0,9})(?![\w-])")
TOPICS = ("open issues", "milestones", "rollout", "code freeze", "QA decision")
PRONOUN = re.compile(r"\b(its|it|that issue|this issue|that milestone|this milestone|that one)\b", re.I)


class Clarification(ValueError):
    pass


def summarize(question):
    refs = list(dict.fromkeys(ref.upper() for ref in REFERENCE.findall(question)))
    q = question.casefold().replace("open github issues", "open issues")
    if not refs:
        refs = [name for name in TOPICS if re.search(r"\b" + name.casefold() + r"\b", q)]
    if re.search(r"\b(list|show all|how many)\b", q):
        intent = "list"
    elif re.search(r"\b(deadline|due|when|date)\b", q):
        intent = "deadline"
    elif re.search(r"\b(who|owner|assigned)\b", q):
        intent = "owner"
    elif re.search(r"\b(status|open|closed|state)\b", q):
        intent = "status"
    else:
        intent = "question"
    if len(refs) > MAX_ENTITIES:
        return "list", []
    return intent, refs


def rewrite(question, history):
    question = question.strip()
    if not question:
        raise ValueError("Enter a question.")
    if re.fullmatch(r"(?:list|show) (?:them|those)(?: again)?[.!?]*", question, re.I):
        topics = history[-1][1] if history else []
        if not topics or not set(topics) <= {"open issues", "milestones"}:
            raise Clarification("Please specify open issues, milestones or both.")
        return "List all " + " and ".join(topics)
    explicit = REFERENCE.findall(question)
    if explicit:
        if len(explicit) == 1 and history and re.fullmatch(
                r"(?:what about|how about|and)\s+" + re.escape(explicit[0]) + r"[?.!]*", question, re.I):
            templates = {"status": "What is the current status of {}?",
                         "deadline": "When is {} due?", "owner": "Who owns {}?"}
            return templates.get(history[-1][0], "What about {}?").format(explicit[0])
        return question

    short = re.fullmatch(r"(?:and )?(?:status|deadline|owner|still open|when is it due)[?.!]*", question, re.I)
    if not short and not PRONOUN.search(question):
        return question
    # An explicit new topic takes precedence over conversation history.
    if summarize(question)[1]:
        return question
    refs = []
    for intent, entities in reversed(history):
        if entities or intent == "list":
            refs = entities
            break
    if len(refs) != 1 or refs[0] in ("open issues", "milestones"):
        raise Clarification("Which item do you mean? Include an issue key, number or milestone name.")
    ref = refs[0]
    if re.search(r"that milestone|this milestone", question, re.I) and REFERENCE.fullmatch(ref):
        raise Clarification("Which milestone do you mean?")
    if re.search(r"that issue|this issue", question, re.I) and not REFERENCE.fullmatch(ref):
        raise Clarification("Which issue do you mean?")
    if short and not PRONOUN.search(question):
        return f"{question.rstrip('?.!')} for {ref}?"
    return PRONOUN.sub(lambda m: ref + ("'s" if m[0].lower() == "its" else ""), question)
