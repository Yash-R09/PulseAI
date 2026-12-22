from typing import TypedDict


class WorkflowState(TypedDict):
    question: str
    repository: str
    evidence: list[dict]
    follow_up_queries: list[str]
    pending: list[str]
    retrieval_count: int
    rounds: int
    trace: list[dict]
    final_answer: str
    citations: list[str]
