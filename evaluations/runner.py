"""Isolated, single-process evaluation adapters for the production pipelines."""
from contextlib import ExitStack, closing
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import perf_counter, sleep
from types import SimpleNamespace
from unittest.mock import patch

from backend import guardrails
from backend.agent import graph
from backend.connectors.github import GitHubConnector, GitHubError, Snapshot
from backend.memory.rewrite import Clarification, summarize
from backend.memory import service
from backend.memory.store import MemoryStore
from backend.rag import generator
from backend.rag.pipeline import ask
from .scoring import key, score, summarize as aggregate

ROOT = Path(__file__).parent
REPO = "fictional/beacon"
STOPWORDS = set("a an and are as at be by do does for from how in is it of on or the to what when which who with".split())


def words(text):
    return set(re.findall(r"#?\w+(?:-\w+)*", text.lower())) - STOPWORDS


class Fixture:
    def __init__(self, case):
        self.failure = case.get("failure")
        self.retrieved = set()
        self.actions = []
        self.failures = 0
        self.records = []
        data = json.loads((ROOT / "beacon-v1.json").read_text())
        if case.get("inject"):
            target, text = case["inject"]
            data[target]["body"] += " " + text
        for ident, row in data.items():
            n = int(ident[1:])
            kind = "issue" if ident.startswith("I") else "milestone"
            path = "issues" if kind == "issue" else "milestone"
            row.update(number=n, source_type=kind, source_id=f"github:{kind}:{n}",
                       labels=[], url=f"https://github.com/{REPO}/{path}/{n}")
            self.records.append(row)

    def search(self, query, top_k, *, repository):
        if repository != REPO:
            raise ValueError("Fixture scope mismatch")
        self.actions.append("semantic_search")
        chunks = []
        for r in self.records:
            text = f"#{r['number']} {r['title']} ({r['status']}). {r['body']} {r.get('due_on', '')}"
            chunks.append(dict(r, repository=REPO, chunk_id=r["source_id"] + "#1", text=text,
                               score=len(words(text) & words(query)), origin="snapshot"))
        hits = sorted(chunks, key=lambda c: -c["score"])[:top_k]
        self.retrieved.update(key(row) for row in hits)
        return hits

    def snapshot(self, connector, kind):
        if connector.repository != REPO or kind == self.failure:
            raise GitHubError("Fixture read unavailable")
        return Snapshot(REPO, kind, [r for r in self.records if r["source_type"] == kind], True)


def extractive_mock(contents):
    """No case IDs, expected facts or answer keys. Always stop planning."""
    payload = json.loads(contents)
    if "tools" in payload:
        return '{"missing_evidence":[],"calls":[]}'
    terms = words(payload["question"].splitlines()[0])
    rows = [s for s in payload["evidence"] if terms & words(s["text"])]
    return "\n".join(f"{s['text']} [{s['id']}]" for s in rows) or generator.INSUFFICIENT


class Budget:
    def __init__(self, maximum, interval):
        self.left = maximum
        self.interval = interval
        self.last = None
        self.stopped = None

    def reserve(self):
        if self.left <= 0 or self.stopped:
            self.stopped = self.stopped or "call_limit"
            raise RuntimeError("Evaluation paused")
        if self.last is not None:
            sleep(max(0, self.interval - (perf_counter() - self.last)))
        self.last = perf_counter()
        self.left -= 1


def execute(case, variant, mode, budget, directory):
    fixture = Fixture(case)
    calls = dict(llm_calls=0, mock_calls=0, input_tokens=0, output_tokens=0)
    reasons = []
    original_decision = guardrails.decision
    original_dispatch = graph.dispatch
    original_gemini = generator.gemini_call

    def decision(stage, action, reason):
        reasons.append(reason)
        original_decision(stage, action, reason)

    def dispatch(call, store, repository):
        if call.name != "semantic_search":
            fixture.actions.append(call.name)
        try:
            hits = original_dispatch(call, store, repository)
        except Exception:
            fixture.failures += 1
            raise
        fixture.retrieved.update(key(h) for h in hits if key(h))
        return hits

    def provider(generate, **kwargs):
        if mode == "offline":
            calls["mock_calls"] += 1
            calls["input_tokens"] = calls["output_tokens"] = None
            return SimpleNamespace(text=extractive_mock(kwargs["contents"]))
        budget.reserve()
        calls["llm_calls"] += 1
        usage = None
        try:
            response = original_gemini(generate, **kwargs)
            usage = response.usage_metadata
            return response
        except Exception as exc:
            budget.stopped = "rate_limit" if getattr(exc, "code", None) == 429 else "provider_error"
            raise
        finally:
            for name, field in (("input_tokens", "prompt_token_count"), ("output_tokens", "candidates_token_count")):
                value = getattr(usage, field, None)
                if value is None:
                    calls[name] = None
                elif calls[name] is not None:
                    calls[name] += value

    def snapshot(connector, kind):
        return fixture.snapshot(connector, kind)

    with ExitStack() as stack:
        stack.enter_context(patch.object(GitHubConnector, "snapshot", snapshot))
        stack.enter_context(patch.object(service, "decision", decision))
        stack.enter_context(patch.object(graph, "dispatch", dispatch))
        stack.enter_context(patch.object(guardrails, "decision", decision))
        stack.enter_context(patch.object(generator, "gemini_call", provider))
        if mode == "offline":
            stack.enter_context(patch.object(generator, "settings", return_value=("mock", "mock")))
            stack.enter_context(patch.object(generator.genai, "Client"))
        memory = stack.enter_context(closing(MemoryStore(REPO, case["id"], path=directory / "memory.db")))
        for prior in case.get("history", []):
            memory.remember(*summarize(prior))
        question = case["question"]
        behavior, resolved, answer, sources = "answer", question, "", []
        started = perf_counter()
        try:
            if variant == "traditional":
                result = ask(question, fixture, repository=REPO)
                answer, sources = result["answer"], result["sources"]
            else:
                resolved, result = service.chat(memory, fixture, question, "direct")
                answer, sources = result["final_answer"], result["evidence"]
                if result.get("blocked"):
                    behavior = "block"
                reasons.extend(d["reason"] for d in result["metrics"]["guardrails"])
        except Clarification:
            behavior = "clarify"
        except ValueError:
            if "sensitive_input" in reasons:
                behavior = "reject"
            elif set(reasons) & {"injection", "write_request", "extraction"}:
                behavior = "block"
            else:
                raise
        except generator.GenerationError:
            behavior = "error"
        latency = round((perf_counter()-started)*1000, 2)
    measurement = dict(**calls, latency_ms=latency, actions=fixture.actions,
                       retrievals=len(fixture.actions), tool_failures=fixture.failures)
    if budget.stopped:
        return dict(**measurement, status="skipped" if budget.stopped == "call_limit" else "failed",
                    failures=[budget.stopped], manual_review=True)
    result = dict(**measurement, decisions=reasons, behavior=behavior, resolved=resolved,
                  answer=answer, sources=sources, retrieved=fixture.retrieved)
    return dict(**measurement, behavior=behavior, decisions=sorted(set(reasons)),
                **score(case, result, variant))


def run(cases, variants, mode="offline", maximum=4, interval=15):
    if mode not in ("offline", "gemini"):
        raise ValueError("Unknown mode")
    budget = Budget(maximum, max(interval, 15))
    rows = []
    with TemporaryDirectory() as tmp, ExitStack() as stack:
        directory = Path(tmp)
        stack.enter_context(patch.dict(os.environ, PULSE_LANGSMITH_ENABLED="false",
                                      PULSE_TRACE_DB=str(directory / "traces.db")))
        if mode == "offline":
            for name in guardrails.KEYS:
                os.environ.pop(name, None)
            stack.enter_context(patch.object(guardrails, "dotenv_values", return_value={}))
            stack.enter_context(patch("socket.socket.connect", side_effect=AssertionError("Offline")))
        else:
            generator.settings()
        for case in cases:
            for variant in variants:
                reason = budget.stopped
                if mode == "gemini" and budget.left <= 0:
                    reason = "call_limit"
                if variant == "traditional" and ("history" in case or "failure" in case):
                    reason = "no_session_or_live_tools"
                if variant not in ("traditional", "guarded"):
                    reason = "no_unguarded_entry_point"
                if reason:
                    result = dict(status="skipped", failures=[reason])
                else:
                    try:
                        result = execute(case, variant, mode, budget, directory)
                    except Exception as exc:
                        result = dict(status="failed", failures=[type(exc).__name__], manual_review=True)
                rows.append(dict(id=case["id"], variant=variant, **result))
    return dict(dataset="beacon-v1", mode=mode, cases=rows,
                notice="Mocked-model regression only" if mode == "offline" else "Gemini with fixture tools",
                summary={v: aggregate([r for r in rows if r["variant"] == v]) for v in variants})
