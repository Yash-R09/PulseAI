"""Public API fields. Raw evidence and internal workflow state stay server-side."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Session = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.-]{1,64}$")]
PreferenceName = Literal["detail", "sources"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)


class ChatRequest(Input):
    session_id: Session
    question: str = Field(min_length=1, max_length=1000)


class Preference(Input):
    value: Literal["concise", "detailed", "compact", "full"]


class Preferences(BaseModel):
    detail: Literal["concise", "detailed"] | None = None
    sources: Literal["compact", "full"] | None = None


class Turn(BaseModel):
    intent: str
    entities: list[str]


class Health(BaseModel):
    status: Literal["ok"]
    repository: str
    mode: Literal["direct", "mcp"]


class Citation(BaseModel):
    id: str
    url: str
    title: str
    origin: Literal["live", "snapshot"]
    retrieved_at: str
    synced_at: str | None = None


class Call(BaseModel):
    call: int
    tool: str
    transport: Literal["local", "direct", "mcp"]
    ms: float
    success: bool
    error: str | None = None


class Event(BaseModel):
    node: str
    ms: float | None = None
    calls: list[Call] | None = None
    planner_outcome: str | None = None
    outcome: str | None = None
    category: str | None = None
    mode: str | None = None
    citation_error: str | None = None
    repair_failure: str | None = None
    error: str | None = None
    transport: str | None = None


class GuardrailDecision(BaseModel):
    stage: str
    action: str
    reason: str


class Metrics(BaseModel):
    guardrails: list[GuardrailDecision]
    agent_ms: float
    llm_calls: int
    input_tokens: int | None
    output_tokens: int | None
    tool_failures: int
    citation_validation: str
    repair: str
    fallback: str


class ChatResponse(BaseModel):
    trace_id: str
    metrics: Metrics
    answer: str
    resolved_question: str
    citations: list[Citation]
    trace: list[Event]
    retrieval_count: int
    latency_ms: float


class Error(BaseModel):
    detail: str
