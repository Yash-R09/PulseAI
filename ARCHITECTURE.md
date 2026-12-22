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

## GitHub REST connector

GitHubConnector uses the existing HTTPX client for GET requests on api.github.com. Each fetch requests all states, defaults to three pages of 30 items and stops at the configured cap or when the next link disappears. The page cap applies before filtering pull requests from issues. A bounded preview may omit older records.

Only the presence of a next link matters. Reconstructing URLs on the fixed host and disabling redirects keeps optional bearer credentials on that host. Requests use a 10-second HTTPX timeout. Failures raise sanitized GitHubError messages without returning a partial batch or retrying rate limits.

Stable source IDs combine github, record type and GitHub numeric ID. Repository-local numbers remain separate. Preserve raw labels and milestone metadata, map milestone descriptions to body and keep merged_at separate from open or closed status. Retrieved content is untrusted. The connector has no database, generation or tool execution responsibilities.

## Incremental GitHub indexing

GitHubStore shares Chroma storage with the baseline but uses a separate cosine collection. Each chunk carries the lowercase repository, type, original URL, status, title, number and timestamps. IDs combine repository, GitHub type and database ID with a one-based chunk position. SHA-256 hashes cover whitespace-normalized searchable text and individual chunks. Metadata-only updates reuse vectors. Shortened records lose obsolete positions after upserts.

All three REST reads finish before writes. Reconciliation is scoped by repository and type. Only a short first page without links or a terminal subsequent page with a previous link and no next or last link confirms completeness. A full single page without links is deliberately inconclusive. Duplicate IDs suppress pruning. The API supplies paginated reads rather than a transactional snapshot. Concurrent changes can shift pages. Run one writer at a time. Chroma writes across records are not atomic, so rerun after interruption.

## Repository-scoped RAG

The static CLI retains the default VectorStore. GitHubStore.search requires an explicit OWNER/REPO and applies the normalized repository filter inside Chroma before Top-K ranking. Missing records return insufficient evidence without a Gemini call. Local filtering is not an authorization system. Anyone with access to the database may select another repository.

Each record seen during sync gets a UTC synced_at value, including unchanged records via metadata updates. It marks the last local observation, independent of GitHub updated_at. Legacy rows have unknown sync times until refreshed. The shared pipeline sends selected evidence metadata and text to Gemini and validates citation IDs. The CLI resolves IDs to stored URLs, titles, source types and sync times. It never falls back to static content.

The optional setup utility lives outside the application. It previews offline by default. Writes require --apply, a matching authenticated owner and exact repository confirmation. Only the standalone script uses GitHub write endpoints.

## Bounded LangGraph workflow

Each invocation initializes a fresh WorkflowState. Initial retrieval and follow-up retrieval share the same scoped Chroma search. The repository comes from the caller and cannot be selected by the model. The graph also filters returned metadata before sharing evidence with Gemini. The first occurrence of each chunk ID determines its position in the combined evidence.

After initial retrieval, an empty result goes straight to the shared insufficient-evidence response. Otherwise Gemini returns structured lists of missing facts and search questions validated by Pydantic. The application normalizes case, whitespace and terminal question punctuation, rejects repeats and accepts at most two queries per round. A conditional edge stops after two follow-up rounds or five total search calls. Planning errors, missing gaps or no usable queries route to generation using the evidence already collected.

Traditional RAG remains callable without LangGraph. The graph calls the same answer_from_hits function once, assigning IDs after deduplication and checking citations without an additional search. Final generation errors remain visible to the caller. The ephemeral trace contains node names, elapsed milliseconds, routing outcomes and executed searches. It excludes raw planner responses, evidence bodies and hidden reasoning. No checkpoint or background sync is used.
