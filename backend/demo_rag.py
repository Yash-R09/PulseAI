from contextlib import closing

from backend.rag.generator import GenerationError, settings
from backend.rag.pipeline import ask
from backend.rag.vector_store import VectorStore


def main():
    try:
        settings()
    except GenerationError as exc:
        print(exc)
        return

    with closing(VectorStore()) as store:
        if not store.collection.count():
            print("Empty index. Run python -m backend.demo_vector_store first.")
            return
        print("Questions and retrieved passages go to Gemini. Type exit to stop.")
        while True:
            try:
                question = input("Beacon> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if question.lower() in ("quit", "exit"):
                break
            if not question:
                continue
            try:
                result = ask(question, store)
            except GenerationError as exc:
                print(exc)
                continue
            print(result["answer"])
            for source in result["sources"]:
                if source["id"] in result["citations"]:
                    print(f"[{source['id']}] {source['chunk_id']}")


if __name__ == "__main__":
    main()
