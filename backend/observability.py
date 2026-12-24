"""Per-invocation operational metrics. No prompts, arguments, evidence or responses."""
from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import wraps
import json
import logging
import math
import os
from pathlib import Path
import sqlite3
from time import perf_counter
from uuid import uuid4

from langsmith import Client, tracing_context

DB = Path(__file__).parent / "data" / "traces" / "runs.sqlite3"
_current = ContextVar("pulse_run", default=None)
_pending = ContextVar("pulse_http", default=None)
log = logging.getLogger(__name__)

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


def export(run):
    if os.getenv("PULSE_LANGSMITH_ENABLED", "").lower() != "true":
        return
    key = os.getenv("LANGSMITH_API_KEY")
    if not key:
        log.warning("LangSmith export skipped: missing key")
        return
    client = Client(api_key=key, auto_batch_tracing=False, omit_traced_runtime_info=True,
                    timeout_ms=2500, tracing_mode="langsmith")
    try:
        client.create_run("PulseAI agent", {}, "chain", project_name="PulseAI",
                          id=run["trace_id"], start_time=run["started_at"],
                          end_time=run["ended_at"], outputs={}, extra={"metadata": run})
    finally:
        client.close()


def publish(run, latency):
    run["latency_ms"] = latency
    for sink in (persist, export):
        try:
            sink(run)
        except Exception:
            log.warning("Operational trace sink failed for %s", run["trace_id"])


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
