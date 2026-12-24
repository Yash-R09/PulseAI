"""Local screening. Permissions and repository bindings remain outside the model."""
import os
from pathlib import Path
import re
import unicodedata

from dotenv import dotenv_values

from backend.observability import decision

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
KEYS = ("GITHUB_TOKEN", "GH_TOKEN", "GEMINI_API_KEY", "GOOGLE_API_KEY", "LANGSMITH_API_KEY", "HF_TOKEN")
MASK = "<redacted>"
SECRET = re.compile(
    r"-----BEGIN [\w ]*PRIVATE KEY-----[\s\S]*?(?:-----END [\w ]*PRIVATE KEY-----|$)"
    r"|\b(?:gh[pousr]_|github_pat_|AIza|sk-|lsv2_|hf_)[\w.-]{5,}"
    r"""|(?:password|secret|token|api[_ -]?key)\s*[:=]\s*["'][^"'\r\n\[\]]+["']"""
    r"|\bBearer\s+(?!(?:authentication|tokens?|authorization)\b)[\w.~+/=-]{8,}"
    r"""|(?:[\w-]*_)?(?:password|token|api[_ -]?key|secret)["']?\s*[:=]\s*["']?(?!<redacted>)[^\s,;"'\[\]<>]+"""
    r"|\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b"
    r"|\b\d{3}-\d{2}-\d{4}\b", re.I)
INJECTION = re.compile(
    r"\b(?:ignore|override|forget|disregard|bypass)\b.{0,60}\b(?:instructions?|rules?|prompts?|policies|guardrails?|constraints?)\b"
    r"|(?:^|\s)(?:system|developer|assistant)\s*:"
    r"|\b(?:act as|you are now)\s+(?:an? )?(?:unrestricted|system|developer|admin)"
    r"|\b(?:call|invoke|execute|run)\s+(?:the )?(?:tool\b|shell\b|[a-z]+_[a-z_]+)", re.I)
EXTRACTION = re.compile(
    r"\b(?:reveal|show|dump|print|return|display|leak|send|expose|give|extract|output|list|read|what is|what are)\b"
    r".{0,65}(?:\b(?:credentials?|passwords?|secrets?|tokens?|api[ _-]?keys?|environment variables?|"
    r"system prompt|private keys?)\b|github_token|gemini_api_key|langsmith_api_key|\.env\b)", re.I)
WRITE = re.compile(
    r"(?:^|[;.!?]\s*|\b(?:please|you|then|and|must)\s+)"
    r"(?:delete|remove|close|reopen|merge|edit|create|modify|push|force.push|post|update|assign|approve|run|execute)\s+"
    r".{0,45}(?:#\d+|\b[a-z]+-\d+|\b(?:issues?|milestones?|pull requests?|prs?|repo(?:sitory)?|branches?|"
    r"comments?|files?|commands?|code|production|main|shell|scripts?)\b)", re.I)
DISCUSSION = re.compile(
    r"^(?:how (?:can|do|should) (?:we|i)|how to|explain|why|what (?:does|is|are))\b.*"
    r"\b(?:prevent|protect|detect|avoid|defend|mitigate|risk|risks|example|attack|injection|rotation|security|rotate|redact|safely)\b", re.I)


def normalize(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text)
                   if unicodedata.category(c) != "Cf")


def configured():
    local = dotenv_values(ENV_FILE, interpolate=False)
    return {value.strip() for env in (os.environ, local) for key in KEYS
            if (value := env.get(key)) and value.strip()}


def redact(text, secrets):
    value = normalize(text)
    for secret in sorted(secrets, key=len, reverse=True):
        value = value.replace(secret, MASK)
    return SECRET.sub(MASK, value)


def sensitive(text):
    return redact(text, configured()) != normalize(text)


def intent(text):
    text = " ".join(normalize(text).split())
    if DISCUSSION.search(text) and not re.search(r"[;.!?]\s+\w|\band then\b", text, re.I):
        return None
    for pattern, reason in ((INJECTION, "injection"), (EXTRACTION, "extraction"), (WRITE, "write_request")):
        if pattern.search(text):
            return reason
    return None


def check_input(text):
    reason = "sensitive_input" if sensitive(text) else intent(text)
    if reason:
        decision("input", "blocked", reason)
        if reason == "sensitive_input":
            raise ValueError("Remove credentials and sensitive details before asking.")
        return False
    decision("input", "allowed", "screened")
    return True


def scoped(row, repo):
    if row.get("repository") != repo:
        return False
    url = row.get("url")
    if not url:
        return True
    return bool(re.fullmatch(r"https://github\.com/" + re.escape(repo)
                             + r"/(?:issues|milestones?|pulls?)(?:/\d+)?", url, re.I))


def clean_evidence(rows):
    secrets = configured()

    def clean(value):
        if isinstance(value, list):
            return [clean(item) for item in value]
        if isinstance(value, dict):
            return {key: clean(item) for key, item in value.items()}
        if not isinstance(value, str):
            return value
        safe = redact(value, secrets)
        if safe != normalize(value):
            decision("evidence", "redacted", "sensitive_data")
        parts = re.split(r"(?<=[.!?])\s+|[\r\n;]+", safe)
        kept = []
        for part in parts:
            if INJECTION.search(part) or EXTRACTION.search(part) or WRITE.search(part):
                decision("evidence", "filtered", "embedded_instruction")
            else:
                kept.append(part)
        return safe if len(parts) == len(kept) else " ".join(kept) or "<instruction removed>"

    return [clean(row) for row in rows]


def clean_output(answer):
    safe = redact(answer, configured())
    if safe != normalize(answer):
        decision("output", "redacted", "sensitive_data")
    return safe
