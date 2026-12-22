# Architecture decisions

## Accepted for setup

- Isolate Python dependencies in a repository-local virtual environment. Keep direct dependencies in backend/requirements.txt.
- Keep fictional Markdown sources under backend/data/documents so future tests can run against stable evidence without GitHub access.
- Reserve backend/rag for retrieval code and tests for independent checks. Defer framework, model and storage choices until evaluation criteria are defined.

## Proposed boundaries for later review

Access live GitHub data through a read-only Model Context Protocol (MCP) integration. Keep source URLs and retrieval timestamps so answers can cite evidence and flag stale records.

Separate persistent memory by user and repository. Apply access checks before retrieval and treat retrieved text as untrusted input. Trace tool calls and retrieval timing without logging credentials. Evaluate citation accuracy, handling of missing evidence and access isolation using repeatable test cases.

## Embedding demonstration

Use sentence-transformers/all-MiniLM-L6-v2 for 384-dimensional sentence vectors. Load it on first use and reuse it within the process. A cached model supports offline runs with HF_HUB_OFFLINE=1. A fresh environment needs the model files first.

Compute cosine similarity as the dot product divided by the product of the two vector lengths. Cosine is undefined for a zero vector, so this demo returns 0.0 by convention. Scores measure similarity, not probability.

## Retrieval

Read Markdown files in filename order. Split on whitespace into 80-word windows advancing 65 words to retain 15 words of context. Stop once the last word is covered. IDs combine filename and one-based position and may change after editing.

Embed all chunks together once per Retriever instance. Rebuild after source edits. For each query, embed only the question and sort by descending cosine similarity. Ties retain file and chunk order. An exhaustive scan is simple for this small corpus. Blank questions and empty indexes yield no hits.

## Persistent retrieval

VectorStore opens backend/data/chroma/ independently of document ingestion. For an initial load or refresh, pass a Retriever to upsert. This reuses the baseline MiniLM vectors, text, filename metadata and filename#position IDs. Repeating an upsert replaces matching IDs. Removed files or shortened documents can leave stale IDs, so rebuild the collection after deletions.

Chroma's embedding function is disabled. Searches embed only the question with the same MiniLM model so vectors share a coordinate system. The HNSW index uses cosine distance. Return 1 minus distance to compare with baseline cosine similarity. Approximate search may differ from exhaustive ranking on larger datasets.

## Traditional RAG

The CLI reopens the local Chroma collection. Each question gets an independent search. The pipeline gives hits request-local IDs in rank order and sends a JSON question and evidence list through google-genai. Separate system instructions tell Gemini to treat passages as untrusted data, cite evidence and abstain when needed. This reduces risk but cannot guarantee compliance.

The result contains answer, sources (including text, score, source filename, chunk ID and request ID) and deduplicated citations. Unknown or malformed bracket references and uncited answers other than the fixed abstention are rejected. Membership checks cannot establish factual correctness or whether a passage supports a claim.

Empty retrieval skips generation. The client makes one attempt with a 30-second timeout. Rate limits and other SDK failures produce safe messages without raw exception details. Credentials stay local to the ignored project .env or environment and are excluded from prompts.
