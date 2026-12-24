"""Identify evidence needs independently of the planner's stop decision."""
import re

from backend.memory.rewrite import REFERENCE
from backend.rag.citations import CITATION, label
from backend.rag.generator import INSUFFICIENT
from .tools import ToolCall

TOPICS = {
    "requirements": r"requirements?|acceptance criteria|specifications?",
    "ownership": r"owners?|owns?|owned|ownership|assignees?|assigned|responsible|in charge",
    "status": r"status|state|open|closed|resolved",
    "blockers": r"blockers?|blocking|blocked|blocks?|risks?|dependencies",
    "QA": r"qa|quality assurance|sign[- ]?off|approval",
    "deadlines": r"deadlines?|due|milestones?|dates?|timeline|schedule|when",
    "readiness": r"ready|readiness|go[ -]live|safe to (?:ship|deploy)|can we (?:ship|deploy|release)",
}
REQUIREMENT = re.compile(r"^\s*(R\d+)\b", re.I)
OWNER = re.compile(r"\b(?:owns|owned by|owner(?=\s*:)|assigned to|responsible for)\b", re.I)


def requested(question):
    return {name for name, pattern in TOPICS.items()
            if re.search(r"\b(?:" + pattern + r")\b", question, re.I)}


def references(question):
    return list(dict.fromkeys(ref.upper() for ref in REFERENCE.findall(question)))


def release_review(topics):
    return "readiness" in topics or len(topics & {"blockers", "QA", "deadlines"}) >= 2


def priority_calls(question, topics, evidence):
    refs = references(question) if topics & {"status", "ownership"} else []
    calls = []
    if release_review(topics):
        calls = [ToolCall(name=name, arguments={}) for name in ("list_open_issues", "list_milestones")]
        # Open issues alone cannot establish whether a required ticket was closed.
        for row in evidence:
            if row.get("origin") == "live" and row.get("source_type") == "milestone":
                for ref in references(row.get("body", "")):
                    if not any(ref in references(h.get("title", "")) for h in evidence
                               if h.get("origin") == "live" and h.get("source_type") == "issue"):
                        refs.append(ref)
    lookups = [ToolCall(name="get_issue_by_reference", arguments={"reference": ref})
               for ref in dict.fromkeys(refs)]
    return lookups + calls


def owner_details(row):
    names = row.get("assignees") or []
    if names:
        return "Assigned to " + ", ".join("@" + label(name) for name in names)
    for sentence in re.split(r"(?<=[.!?])\s+|\n", row.get("body", "")):
        if OWNER.search(sentence):
            return "Issue description: " + label(sentence)
    return "Ownership unavailable in the live issue"


def supplement(answer, question, topics, sources):
    """Fill gaps from identified records without inventing facts or source IDs."""
    lines = []
    live = [s for s in sources if s.get("origin") == "live"]
    issues = [s for s in live if s.get("source_type") == "issue"]
    milestones = [s for s in live if s.get("source_type") == "milestone"]
    refs = references(question)
    if "requirements" in topics:
        records = {}
        for row in sources:
            match = REQUIREMENT.match(row.get("title", ""))
            if match and row.get("source_type") == "issue":
                records.setdefault(match[1].upper(), row)
        for key, row in records.items():
            if not any(re.search(r"\b" + key + r"\b", line, re.I) and f"[{row['id']}]" in line
                       for line in answer.splitlines()):
                title = row["title"]
                # Snapshot chunks begin with the issue title and state, followed by details.
                details = row.get("body") or row["text"].partition(f"{title} {row.get('status')}")[2]
                description = label(title + " " + details)
                lines.append(f"{row['origin'].capitalize()} requirement: {description} [{row['id']}]")
        if not records and not re.search(r"\brequirements?\b", answer, re.I):
            lines.append("Release requirements unavailable in the retrieved records.")

    for ref in refs if topics & {"status", "ownership"} else []:
        row = next((s for s in issues if s.get("reference") == ref and s.get("complete")), None)
        if not row:
            lines.append(f"{ref}: live {'status and ownership' if 'ownership' in topics else 'status'} unavailable.")
        elif "ownership" in topics:
            lines.append(f"{ref} {owner_details(row)} [{row['id']}]")

    if release_review(topics):
        gates = [s for s in milestones if "QA" in requested(s.get("title", "") + " " + s.get("body", ""))]
        dependencies = {ref for s in gates for ref in references(s.get("body", ""))}
        blockers = [s for s in issues if dependencies.intersection(references(s.get("title", "")))
                    or re.search(r"\bblock(?:er|ing|s)?\b", s.get("title", ""), re.I)]
        for row in blockers:
            if not any(f"[{row['id']}]" in line and row["status"] in line.lower()
                       for line in answer.splitlines()):
                lines.append(f"Blocker: {label(row['title'])} ({row['status']}) [{row['id']}]")
        missing = dependencies.difference(ref for s in blockers for ref in references(s["title"]))
        if missing:
            lines.append("Live blocker status unavailable for " + ", ".join(sorted(missing)) + ".")
        elif not blockers and "blockers" in topics:
            lines.append("Current blockers could not be verified.")
        if "QA" in topics or "readiness" in topics:
            criteria = [s for s in gates if s.get("body")]
            if not criteria:
                lines.append("QA impact unavailable in live milestone evidence.")
            for row in criteria:
                if row["body"].casefold() not in answer.casefold() or f"[{row['id']}]" not in answer:
                    lines.append(f"QA condition: {label(row['body'])} [{row['id']}]")
        if "deadlines" in topics:
            dated = [s for s in milestones if s.get("due_on")]
            if not dated:
                lines.append("Live milestone deadlines unavailable.")
            for row in dated:
                date = row["due_on"][:10]
                if date not in answer or f"[{row['id']}]" not in answer:
                    lines.append(f"{label(row['title'])}: {date} [{row['id']}]")
        if "readiness" in topics and not re.search(r"\b(ready|readiness|go[ -]live)\b", answer, re.I):
            lines.append("Production readiness is unconfirmed.")
    elif len(topics) > 1:
        for topic in sorted(topics & {"blockers", "deadlines", "QA"}):
            if topic not in requested(answer):
                lines.append(f"{topic} information unavailable.")
    if answer == INSUFFICIENT:
        # Do not turn an uncited abstention into a successful factual response.
        return "\n".join(lines) if any(CITATION.search(line) for line in lines) else answer
    return "\n".join([answer, *lines])
