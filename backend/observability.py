"""Per-invocation operational metrics. No prompts, arguments, evidence or responses."""
from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import wraps
import json
import logging
import math
import os
import re
from pathlib import Path
import sqlite3
from time import perf_counter
from uuid import UUID, uuid4

import requests

from langsmith import Client, agent_address, tracing_context
from langsmith.utils import LangSmithUserError

DB = Path(__file__).parent / "data" / "traces" / "runs.sqlite3"
_current = ContextVar("pulse_run", default=None)
_pending = ContextVar("pulse_http", default=None)
# Route INFO diagnostics through the existing Uvicorn console handler.
log = logging.getLogger("uvicorn.error.pulseai")

# No arbitrary strings cross this boundary, including exception messages.
FIELDS = {
    "node": {"initial", "follow_up", "plan", "generate", "shutdown"},
    "tool": {"semantic_search", "get_issue_by_reference", "list_open_issues", "list_milestones"},
    "transport": {"local", "direct", "mcp"},
    "mode": {"generated", "direct", "structured_list", "partial", "unavailable",
             "repaired", "fallback", "lookup_only", "failed"},
    "outcome": {"stop", "search", "required_live", "planner_failed"},
    "category": {"configuration", "invalid_schema", "invalid_json", "invalid_plan", "timeout",
                 "network", "rate_limit", "sdk_error", "access_denied", "empty_response", "request_rejected"},
    "error": {"startup_failed", "shutdown_failed", "lookup_failed", "disconnected", "tool_failed",
              "timeout", "scope_mismatch", "invalid_result", "tool_unavailable"},
    "citation_error": {"unknown_citation", "malformed_citation", "missing_citation",
                       "missing_answer", "instruction_echo"},
}
FIELDS["planner_outcome"] = FIELDS["outcome"]
FIELDS["repair_failure"] = FIELDS["citation_error"] | FIELDS["category"]


DECISIONS = {
    ("input", "allowed", "screened"),
    ("input", "blocked", "injection"),
    ("input", "blocked", "extraction"),
    ("input", "blocked", "write_request"),
    ("input", "blocked", "sensitive_input"),
    ("evidence", "redacted", "sensitive_data"),
    ("evidence", "filtered", "embedded_instruction"),
    ("tool", "blocked", "invalid_call"),
    ("tool", "blocked", "scope_mismatch"),
    ("output", "redacted", "sensitive_data"),
}


def decision(stage, action, reason):
    run = _current.get()
    if run is not None and (stage, action, reason) in DECISIONS:
        entry = dict(stage=stage, action=action, reason=reason)
        if entry not in run["guardrails"]:
            run["guardrails"].append(entry)


def sanitized(event):
    row = {k: event[k] if event[k] in allowed else "other"
           for k, allowed in FIELDS.items() if isinstance(event.get(k), str)}
    for key in ("ms", "call"):
        if type(event.get(key)) in (float, int) and math.isfinite(event[key]):
            row[key] = event[key]
    if type(event.get("success")) is bool:
        row["success"] = event["success"]
    if "calls" in event:
        row["calls"] = [sanitized(call) for call in event["calls"]]
    return row


def record(event):
    run = _current.get()
    if run is not None:
        run["nodes"].append(sanitized(event))
    return event


def gemini_call(generate, **kwargs):
    run = _current.get()
    if run is None:
        return generate(**kwargs)
    run["llm_calls"] += 1
    response = None
    try:
        response = generate(**kwargs)
        return response
    finally:
        usage = getattr(response, "usage_metadata", None)
        for metric, field in (("input_tokens", "prompt_token_count"),
                              ("output_tokens", "candidates_token_count")):
            count = getattr(usage, field, None)
            if type(count) is not int or count < 0:
                run[metric] = None
            else:
                run["known_" + metric] += count
                if run[metric] is not None:
                    run[metric] += count


def database():
    path = Path(os.getenv("PULSE_TRACE_DB") or DB)
    path.parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(path, timeout=5)


def persist(run):
    with closing(database()) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, metrics TEXT NOT NULL)")
        db.execute("INSERT INTO runs VALUES (?, ?)", (run["trace_id"], json.dumps(run)))


DEFAULT_ENDPOINT = "https://api.smith.langchain.com"
ENDPOINTS = {DEFAULT_ENDPOINT, *(
    f"https://{region}.api.smith.langchain.com" for region in ("eu", "apac", "aws", "azure")
)}


def rejection_reason(content):
    """Project server errors onto known terms only. Never log echoed values."""
    if not content:
        return "empty_response"
    if len(content) > 8192:
        return "oversized_response"
    try:
        data = json.loads(content)
    except (ValueError, UnicodeError, RecursionError):
        data = content.decode("utf-8", errors="replace")

    def messages(item, depth=0):
        if depth > 4:
            return
        if isinstance(item, str):
            yield item
        elif isinstance(item, list):
            for child in item[:4]:
                yield from messages(child, depth + 1)
        elif isinstance(item, dict):
            for key in ("detail", "error", "errors", "message", "msg", "code", "type", "loc"):
                yield from messages(item.get(key), depth + 1)

    # Ignore input, context, headers and arbitrary identifiers, including UUIDs.
    text = " ".join(messages(data)).lower().replace("_", " ").replace("-", " ")
    terms = ("dotted order", "trace id", "run id", "parent run id", "session id",
             "session name", "project name", "address", "agent", "environment", "workspace",
             "start time", "end time", "metadata", "run type", "uuid", "timestamp",
             "missing", "required", "invalid", "not found", "does not match", "mismatch",
             "cannot be combined", "mutually exclusive", "unsupported", "malformed",
             "already exists", "too large", "permission denied", "forbidden")
    matches = [term.replace(" ", "_") for term in terms if re.search(r"\b" + term + r"\b", text)]
    return ",".join(matches[:8])[:120] or "unrecognized_response"


class ExportSession(requests.Session):
    """Observe only the synchronous ingestion status, including SDK-ignored conflicts."""

    def __init__(self, endpoint):
        super().__init__()
        self.destination = endpoint + "/runs"
        self.status = None
        self.reason = "unavailable"
        self.failure = "sdk_error"

    def request(self, method, url, **kwargs):
        if method != "POST" or url != self.destination:
            self.failure = "unexpected_destination"
            raise ValueError("Unexpected LangSmith request")
        kwargs["allow_redirects"] = False
        try:
            response = super().request(method, url, **kwargs)
        except requests.Timeout:
            self.failure = "timeout"
            raise
        except requests.ConnectionError:
            self.failure = "network"
            raise
        self.status = response.status_code
        if self.status >= 400:
            self.reason = rejection_reason(response.content)
        return response


def export(run):
    if os.getenv("PULSE_LANGSMITH_ENABLED", "").strip().lower() != "true":
        return
    trace = run["trace_id"]
    key = os.getenv("LANGSMITH_API_KEY", "").strip()
    agent_id = os.getenv("LANGSMITH_AGENT_ID", "").strip()
    environment = os.getenv("LANGSMITH_AGENT_ENVIRONMENT", "").strip()
    endpoint = os.getenv("LANGSMITH_ENDPOINT", "").strip().rstrip("/") or DEFAULT_ENDPOINT
    workspace = os.getenv("LANGSMITH_WORKSPACE_ID", "").strip()
    if not key:
        log.warning("LangSmith export failed category=missing_key trace_id=%s", trace)
        return
    try:
        if workspace:
            workspace = str(UUID(workspace))
    except ValueError:
        log.warning("LangSmith export failed category=invalid_workspace trace_id=%s", trace)
        return
    if endpoint not in ENDPOINTS or os.getenv("LANGSMITH_RUNS_ENDPOINTS"):
        log.warning("LangSmith export failed category=invalid_endpoint trace_id=%s", trace)
        return

    # An explicit project would override the SDK's ambient agent destination.
    if agent_id or environment:
        try:
            destination = {"address": agent_address(agent_id, environment)}
        except LangSmithUserError:
            log.warning("LangSmith export failed category=invalid_agent_address trace_id=%s", trace)
            return
    else:
        destination = {"project_name": os.getenv("LANGSMITH_PROJECT", "").strip() or "PulseAI"}

    with ExportSession(endpoint) as session:
        try:
            client = Client(api_url=endpoint, api_key=key, workspace_id=workspace,
                            session=session, auto_batch_tracing=False,
                            omit_traced_runtime_info=True, timeout_ms=2500,
                            tracing_mode="langsmith")
            try:
                # One completed root run. Use its UTC start and UUID for both identifiers.
                started = datetime.fromisoformat(run["started_at"]).astimezone(timezone.utc)
                order = started.strftime("%Y%m%dT%H%M%S%fZ") + trace
                client.create_run("PulseAI agent", {}, "chain", **destination,
                                  dotted_order=order,
                                  id=trace, trace_id=trace, start_time=run["started_at"],
                                  end_time=run["ended_at"], outputs={}, extra={"metadata": run})
            finally:
                client.close()
        except Exception:
            # The SDK may include response bodies and credentials in exceptions.
            if session.status is None:
                log.warning("LangSmith export failed category=%s trace_id=%s", session.failure, trace)
                return

        code = session.status
        if code is None:
            category = "no_request"
        elif 200 <= code < 300:
            log.info("LangSmith export accepted http=%d trace_id=%s", code, trace)
            return
        else:
            category = {401: "authentication", 403: "authorization", 404: "not_found",
                        408: "timeout", 409: "conflict", 429: "rate_limit"}.get(
                            code, "server" if code >= 500 else "rejected")
        log.warning("LangSmith export failed category=%s http=%s reason=%s trace_id=%s",
                    category, code, session.reason, trace)


def publish(run, latency):
    run["latency_ms"] = latency
    for sink in (persist, export):
        try:
            sink(run)
        except Exception:
            log.warning("%s failed trace_id=%s", "LangSmith export" if sink is export else "Local trace",
                        run["trace_id"])


@contextmanager
def request_window(start):
    """Include API queueing and memory work, then release the gate before export."""
    pending = []
    token = _pending.set(pending)
    try:
        yield
    finally:
        _pending.reset(token)
        for run in pending:
            publish(run, round((perf_counter() - start) * 1000, 2))


def observe(fn):
    @wraps(fn)
    def invoke(*args, **kwargs):
        start = perf_counter()
        run = dict(trace_id=str(uuid4()), started_at=datetime.now(timezone.utc).isoformat(),
                   nodes=[], guardrails=[], llm_calls=0, input_tokens=0, output_tokens=0,
                   known_input_tokens=0, known_output_tokens=0)
        token = _current.set(run)
        result = None
        try:
            # Even ambient LangChain settings must not export the raw graph.
            with tracing_context(enabled=False, parent=False):
                result = fn(*args, **kwargs)
            return result
        finally:
            _current.reset(token)
            run["ended_at"] = datetime.now(timezone.utc).isoformat()
            run["agent_ms"] = round((perf_counter() - start) * 1000, 2)
            nodes = run["nodes"]
            calls = [c for n in nodes for c in n.get("calls", [])]
            final = next((n for n in reversed(nodes) if n["node"] == "generate"), {})
            mode = final.get("mode")
            run["success"] = result is not None
            run["retrieval_count"] = len(calls)
            run["tool_failures"] = sum(not c["success"] for c in calls)
            run["citation_validation"] = ("valid" if result and result["citations"] else
                                          "not_applicable" if result else "not_completed")
            run["repair"] = ("failed" if mode == "fallback" else
                             "succeeded" if mode == "repaired" else "not_attempted")
            run["fallback"] = mode if mode in ("fallback", "lookup_only", "unavailable", "partial") else "none"
            if result is not None:
                result["trace_id"] = run["trace_id"]
                result["metrics"] = {k: v for k, v in run.items()
                                     if k not in ("nodes", "started_at", "ended_at", "trace_id")}
            pending = _pending.get()
            if pending is None:
                publish(run, run["agent_ms"])
            else:
                pending.append(run)
    return invoke


def summary():
    with closing(database()) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='runs'").fetchone():
            rows = []
        else:
            rows = [json.loads(r[0]) for r in db.execute("SELECT metrics FROM runs")]
    times = sorted(r["latency_ms"] for r in rows)
    n = len(rows)
    tools = {}
    for row in rows:
        for node in row["nodes"]:
            for call in node.get("calls", []):
                counts = tools.setdefault(call["tool"], dict(attempts=0, failures=0))
                counts["attempts"] += 1
                counts["failures"] += not call["success"]
    for counts in tools.values():
        counts["failure_rate"] = counts["failures"] / counts["attempts"]
    report = dict(requests=n, failed_requests=sum(not r["success"] for r in rows),
                  average_ms=round(sum(times)/n, 2) if n else None,
                  p95_ms=times[math.ceil(.95*n)-1] if n else None,
                  tools=tools, llm_calls=sum(r["llm_calls"] for r in rows))
    for key in ("input_tokens", "output_tokens"):
        known = [r[key] for r in rows if r[key] is not None]
        report[key] = dict(known_total=sum(r["known_" + key] for r in rows), unknown_requests=n-len(known))
    return report


if __name__ == "__main__":
    print(json.dumps(summary(), indent=2))
