from backend.rag.retriever import Retriever


def main():
    index = Retriever()
    print("Index dimensions:", index.embeddings.shape)
    questions = [
        "What fields are required in Project Beacon's CSV milestone export?",
        "What staging blocker prevents Project Beacon from closing B-17?",
        "What are Project Beacon's release deadlines for code freeze and rollout?",
    ]
    for question in questions:
        print("\n", question)
        for hit in index.search(question, top_k=2):
            print(f"{hit['score']:.4f}  {hit['chunk_id']}  {hit['text'][:90]}...")


if __name__ == "__main__":
    main()
