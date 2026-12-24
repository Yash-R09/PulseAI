"""Read-only tools. The caller binds the repository outside the model schema."""
import re
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.guardrails import scoped
from backend.observability import decision
from backend.connectors.github import GitHubConnector, GitHubError


class StrictModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)


class SearchArgs(StrictModel):
    query: str = Field(min_length=1, max_length=1000)


class ReferenceArgs(StrictModel):
    reference: str = Field(pattern=r"^(#[1-9][0-9]{0,9}|[a-zA-Z][a-zA-Z0-9]{0,19}-[0-9]{1,10})$")


class ListArgs(StrictModel):
    pass


class ToolCall(StrictModel):
    name: Literal["semantic_search", "get_issue_by_reference", "list_open_issues", "list_milestones"]
    arguments: SearchArgs | ReferenceArgs | ListArgs

    @model_validator(mode="after")
    def check_arguments(self):
        if not isinstance(self.arguments, TOOLS[self.name][0]):
            raise ValueError("Arguments do not match tool.")
        return self


def now():
    return datetime.now(timezone.utc).isoformat()


def semantic_search(store, connector, args):
    """Search local synchronized passages by meaning. Supply query only."""
    # A release inventory can span several issues, including closed ones.
    limit = 12 if re.search(r"\b(requirements?|acceptance criteria|specifications?)\b", args.query, re.I) else 3
    hits = store.search(args.query, limit, repository=connector.repository)
    if any(not scoped(hit, connector.repository) for hit in hits):
        decision("tool", "blocked", "scope_mismatch")
    timestamp = now()
    return [dict(hit, origin="snapshot", retrieved_at=timestamp)
            for hit in hits if scoped(hit, connector.repository)]


def live_rows(connector, kind, select, title, *, listing=True):
    snapshot = connector.snapshot(kind)
    repo = connector.repository
    if snapshot.repository != repo or snapshot.kind != kind:
        raise GitHubError("Unexpected scope.")
    records = {r["source_id"]: r for r in snapshot.records}
    if any(r["source_type"] != kind for r in records.values()):
        raise GitHubError("Unexpected record type.")
    matches = [r for r in records.values() if select(r)]
    complete = snapshot.complete and len(records) == len(snapshot.records)
    meta = dict(repository=repo, origin="live", retrieved_at=now(), complete=complete)
    hits = []
    if listing or not matches or len(matches) > 1 or not complete:
        path = "issues" if kind == "issue" else "milestones"
        url = f"https://github.com/{repo}/{path}"
        coverage = "Complete scan" if complete else "Partial scan, total unknown"
        text = f"{coverage}. {title}: {len(matches)} observed."
        if not listing and len(matches) > 1:
            text += " Ambiguous reference. Ask for a GitHub number."
        hits.append(dict(meta, chunk_id=f"{repo}:summary:{title}", title=title,
                         list_kind=kind if listing else None, observed=len(matches),
                         members=[f"{repo}:{r['source_id']}" for r in matches[:10]],
                         url=url, source=url, source_type="summary", text=text))
    for record in matches[:10]:
        key = f"{repo}:{record['source_id']}"
        if kind == "issue" and (type(record["number"]) is not int or record["number"] < 1
                                or record["status"] not in ("open", "closed")):
            raise GitHubError("Invalid issue identity or status.")
        text = (f"{kind} #{record['number']} {record['title']} ({record['status']}). "
                f"Due: {record.get('due_on') or 'unspecified'}. {record['body'][:1200]}")
        hits.append(dict(meta, source_id=key, chunk_id=f"{key}#live", text=text,
                         source_type=kind, status=record["status"], title=record["title"],
                         body=record["body"][:1200], assignees=record.get("assignees", []),
                         number=record["number"], closed_at=record.get("closed_at"),
                         due_on=record.get("due_on"), due_precision=record.get("due_precision"),
                         url=record["url"], source=record["url"], updated_at=record.get("updated_at")))
    return hits


def get_issue_by_reference(store, connector, args):
    """Read live issue status. Supply reference like B-21 (title/label) or #4 (GitHub number)."""
    ref = args.reference

    def matches(record):
        if ref.startswith("#"):
            return record["number"] == int(ref[1:])
        labels = [label["name"] if isinstance(label, dict) else label for label in record["labels"]]
        return (any(ref.casefold() == label.casefold() for label in labels)
                or bool(re.search(r"(?<![\w-])" + re.escape(ref) + r"(?![\w-])",
                                  record["title"], re.I)))

    hits = live_rows(connector, "issue", matches, f"Issues matching {ref}", listing=False)
    if len(hits) == 1 and hits[0]["source_type"] == "issue":
        hits[0]["reference"] = ref.upper()
    return hits


def list_open_issues(store, connector, args):
    """List live open issues excluding pull requests. Supply empty arguments {}."""
    return live_rows(connector, "issue", lambda r: r["status"] == "open", "Open issues")


def list_milestones(store, connector, args):
    """List live open and closed milestones and deadlines. Supply empty arguments {}."""
    return live_rows(connector, "milestone", lambda r: True, "Milestones")


TOOLS = {
    "semantic_search": (SearchArgs, semantic_search),
    "get_issue_by_reference": (ReferenceArgs, get_issue_by_reference),
    "list_open_issues": (ListArgs, list_open_issues),
    "list_milestones": (ListArgs, list_milestones),
}


def dispatch(call: ToolCall, store, repository: str):
    call = ToolCall.model_validate(call.model_dump())
    owner, _, repo = repository.partition("/")
    connector = GitHubConnector(owner, repo)
    schema, handler = TOOLS[call.name]
    args = schema.model_validate(call.arguments.model_dump())
    return handler(store, connector, args)
