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
- [ ] Add agent orchestration, persistent memory, guardrails and observability.

## Traditional RAG

- [x] Added Gemini generation, evidence prompts, citation checks, CLI and configuration template.
- [x] Passed 15 offline tests. A separate cached MiniLM and Chroma check mapped mocked [S1] to deadlines.md#1.
- [ ] Verify a live answer when Gemini credentials and network access are available.
