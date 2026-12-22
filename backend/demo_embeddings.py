from backend.rag.embeddings import cosine_similarity, embed_texts


def main():
    query = "When will Project Beacon be released?"
    sentences = [
        "Project Beacon is scheduled to launch on January 15, 2027.",
        "Project Beacon exports milestones as CSV files.",
        "The gardener planted tomatoes in the spring.",
    ]

    vectors = embed_texts([query] + sentences)
    print("Query:", query)
    print("Embedding dimensions (texts, features):", vectors.shape)
    for sentence, vector in zip(sentences, vectors[1:]):
        score = cosine_similarity(vectors[0], vector)
        print(f"{score:.4f}  {sentence}")


if __name__ == "__main__":
    main()
