from backend.rag.retriever import Retriever
from backend.rag.vector_store import VectorStore


def main():
    baseline = Retriever()
    store = VectorStore()
    try:
        store.upsert(baseline)
    finally:
        store.close()

    questions = [
        "What fields are required in Project Beacon's CSV milestone export?",
        "What staging blocker prevents Project Beacon from closing B-17?",
        "What are Project Beacon's release deadlines for code freeze and rollout?",
    ]
    reopened = VectorStore()
    try:
        print("Reopened chunks:", reopened.collection.count())
        for question in questions:
            memory = baseline.search(question, 1)[0]
            disk = reopened.search(question, 1)[0]
            print(question)
            print(f"Memory: {memory['source']} {memory['score']:.4f}")
            print(f"Chroma: {disk['source']} {disk['score']:.4f}")
            assert memory["source"] == disk["source"]
    finally:
        reopened.close()


if __name__ == "__main__":
    main()
