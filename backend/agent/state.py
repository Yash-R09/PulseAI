from typing import TypedDict


from .tools import ToolCall


class WorkflowState(TypedDict):
    question: str
    repository: str
    evidence: list[dict]
    follow_up_queries: list[str]
    pending: list[ToolCall]
    executed: list[ToolCall]
    retrieval_count: int
    rounds: int
    trace: list[dict]
    final_answer: str
    citations: list[str]
