# ProjectPulse-AI progress

## 22 December 2026

- [x] Initialize Git on main and create the Python 3.12.6 virtual environment.
- [x] Create the package scaffold, test directory, documentation and three fictional Beacon sources.
- [x] Declare both dependencies. Install NumPy 2.1.3 from the local pip cache and verify its import.
- [x] Verified sentence-transformers 6.3.0 and NumPy 2.1.3 in .venv. Hub access returned WinError 10013, but the real MiniLM model was cached.
- [x] Ran python -m backend.demo_embeddings with HF_HUB_OFFLINE=1. Four 384-dimensional vectors ranked launch (0.8875), CSV (0.5288), gardening (0.1051). Verified zero, opposite, identical and perpendicular vectors and empty input.

- [x] Built Markdown ingestion, overlapping chunks and in-memory Top-K retrieval.
- [x] Passed six unit tests. Cached MiniLM ranked the intended source first for all three demo questions (requirements 0.7176, blockers 0.6912, deadlines 0.7793).

- [x] Added ChromaDB 1.5.9 persistence. Run python -m backend.demo_vector_store from the project root in the virtual environment.
- [x] Reopened three stored chunks without embedding documents again. All three top sources and scores matched the baseline to four decimal places. Nine tests passed. Git ignores backend/data/chroma/.

## Future work (deferred)

- [ ] Establish retrieval and citation evaluations with the fictional documents.
- [ ] Integrate live GitHub data via MCP.
- [ ] Add persistent memory, guardrails and observability.

## Traditional RAG

- [x] Added Gemini generation, evidence prompts, citation checks, CLI and configuration template.
- [x] Passed 15 offline tests. A separate cached MiniLM and Chroma check mapped mocked [S1] to deadlines.md#1.
- [x] Verified a live Gemini answer in the GitHub RAG demonstration below.

## Read-only GitHub connector

- [x] Added bounded issue, pull request and milestone previews with stable IDs, metadata and optional token authentication.
- [x] Passed all 21 offline tests, including six mocked GitHub tests covering pagination, filtering, CLI output, authentication, limits and failures.
- [ ] Run the public preview from README.md on a network-enabled machine. The connectivity check to api.github.com returned WinError 10013.
- [x] Implemented incremental GitHub indexing and tested scoped cleanup, partial snapshots, failures and vector reuse.

## Incremental sync verification

- [x] All 28 offline tests passed. Cached MiniLM demo inserted three sources with four embeddings. After reopening, one source each was inserted, updated, skipped and deleted with two new embeddings.
- [x] Verified incremental synchronization with Beacon-Workspace.

## GitHub RAG

- [x] Added repository-filtered search, UTC sync metadata, citation links and a separate interactive GitHub CLI.
- [x] Passed 35 offline tests. Reopened a temporary Chroma index and verified cached MiniLM retrieval with mocked Gemini across two fictional repositories.
- [x] Previewed three milestones and six fictional issues offline. No GitHub writes performed.
- [x] Single observed live demonstration reported by the user. After closing Yash-R09/Beacon-Workspace issue #4, synchronization updated 2 records, skipped 7 and generated 1 new embedding. Gemini correctly reported the issue as closed after synchronization. This observation does not establish general performance.

## Bounded agentic RAG

- [x] Committed the verified GitHub RAG milestone separately as 4475bc4.
- [x] Added typed LangGraph state, Gemini structured planning, scoped retrieval, bounded conditional routing and a comparison CLI.
- [x] Passed 42 offline tests and pip check. A temporary Chroma CLI exercise used cached MiniLM and mocked Gemini. The baseline searched once and the graph searched twice.
- [x] One live comparison reported by the user. Traditional RAG made 1 retrieval call in 2.66 seconds overall. Agentic RAG made 3 retrieval calls in 3.64 seconds overall. Both gave similar correct answers. This single execution establishes no accuracy improvement.
