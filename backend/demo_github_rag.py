"""Ask questions about a single local GitHub snapshot."""
import argparse
from contextlib import closing

from backend.connectors.github import GitHubConnector
from backend.ingestion.sync import GitHubStore
from backend.rag.generator import GenerationError, settings
from backend.rag.pipeline import ask


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", metavar="OWNER/REPO")
    args = parser.parse_args()
    owner, _, repo = args.repository.partition("/")
    try:
        name = GitHubConnector(owner, repo).repository
    except ValueError as exc:
        parser.error(str(exc))

    with closing(GitHubStore()) as store:
        if not store.collection.get(where={"repository": name}, limit=1, include=[])["ids"]:
            print(f"No local records. Run python -m backend.ingestion.sync {name}")
            return
        try:
            settings()
        except GenerationError as exc:
            parser.error(str(exc))
        print(f"Using the local snapshot of {name}. Questions and evidence go to Gemini.")
        print("Type exit to stop.")
        while True:
            try:
                question = input("GitHub> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if question.lower() in ("exit", "quit"):
                break
            if not question:
                continue
            try:
                result = ask(question, store, repository=name)
            except GenerationError as exc:
                print(exc)
                continue
            print(result["answer"])
            for hit in result["sources"]:
                if hit["id"] in result["citations"]:
                    print(f"[{hit['id']}] {hit['source_type']} - {hit['title']!r}")
                    print(hit["url"], "Synced", hit["synced_at"] or "unknown (sync again)")


if __name__ == "__main__":
    main()
