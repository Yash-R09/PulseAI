"""Compare independent single-pass and bounded retrieval on a local snapshot and optional live GitHub reads."""
import argparse
import json
from contextlib import closing
from time import perf_counter

from backend.agent.graph import ask_agent, required_lists
from backend.ingestion.sync import GitHubStore
from backend.rag.generator import GenerationError
from backend.rag.pipeline import ask


def display(label, result, start):
    print(f"\n{label} ({perf_counter() - start:.2f}s)")
    print(result["answer"])
    if "citation_error" in result:
        print("Citation check:", result["citation_error"], result["mode"])
    for hit in result["sources"]:
        if hit["id"] in result["citations"]:
            origin = hit.get("origin", "snapshot")
            print(f"[{hit['id']}] {hit['title']!r} {hit['url']} {origin}",
                  "retrieved", hit.get("retrieved_at", "locally"),
                  "synced", hit.get("synced_at") or "n/a")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", metavar="OWNER/REPO")
    parser.add_argument("question")
    parser.add_argument("--mode", choices=("direct", "mcp"), default="direct",
                        help="Transport for live GitHub reads (default: direct)")
    args = parser.parse_args()
    if not args.question.strip():
        parser.error("Provide a question.")
    if len(args.question.strip()) > 1000:
        parser.error("Limit the question to 1000 characters.")
    print("The agent may read live GitHub records and send evidence to Gemini.")
    with closing(GitHubStore()) as store:
        try:
            start = perf_counter()
            baseline = ask(args.question, store, repository=args.repository)
            if required_lists(args.question):
                print("Baseline preview only. The local top matches may omit records or be out of date.")
            display("Traditional RAG, 1 retrieval", baseline, start)
        except GenerationError as exc:
            print(f"Traditional RAG unavailable. {exc} Continuing with the agent.")
        except ValueError as exc:
            parser.error(str(exc))
        try:
            start = perf_counter()
            state = ask_agent(args.question, store, args.repository, mode=args.mode)
            display(f"LangGraph ({args.mode}), {state['retrieval_count']} retrieval calls",
                    {"answer": state["final_answer"], "sources": state["evidence"],
                     "citations": state["citations"]}, start)
            print(json.dumps(state["trace"], indent=2))
            if any(c.get("transport") == "mcp" and not c["success"]
                   for step in state["trace"] for c in step.get("calls", [])):
                print("MCP read unavailable. Check PULSE_MCP_REPOSITORY and GitHub access. No direct retry.")
        except GenerationError as exc:
            print(f"Agent answer unavailable. {exc} Retry the question after checking Gemini access.")
        except ValueError as exc:
            parser.error(str(exc))


if __name__ == "__main__":
    main()
