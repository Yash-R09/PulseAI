"""Compare independent single-pass and bounded retrieval on one local snapshot."""
import argparse
import json
from contextlib import closing
from time import perf_counter

from backend.agent.graph import ask_agent
from backend.ingestion.sync import GitHubStore
from backend.rag.generator import GenerationError
from backend.rag.pipeline import ask


def display(label, result, start):
    print(f"\n{label} ({perf_counter() - start:.2f}s)")
    print(result["answer"])
    for hit in result["sources"]:
        if hit["id"] in result["citations"]:
            print(f"[{hit['id']}] {hit['title']!r} {hit['url']} synced {hit.get('synced_at')}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", metavar="OWNER/REPO")
    parser.add_argument("question")
    args = parser.parse_args()
    if not args.question.strip():
        parser.error("Provide a question.")
    with closing(GitHubStore()) as store:
        try:
            start = perf_counter()
            baseline = ask(args.question, store, repository=args.repository)
            display("Traditional RAG, 1 retrieval", baseline, start)
            start = perf_counter()
            state = ask_agent(args.question, store, args.repository)
            display(f"LangGraph, {state['retrieval_count']} retrieval calls",
                    {"answer": state["final_answer"], "sources": state["evidence"],
                     "citations": state["citations"]}, start)
            print(json.dumps(state["trace"], indent=2))
        except (ValueError, GenerationError) as exc:
            parser.error(str(exc))


if __name__ == "__main__":
    main()
