# ProjectPulse-AI

A planned agentic retrieval-augmented generation system for answering project questions with traceable evidence from live GitHub activity and project documents.

The local demo ranks passages from three fictional Project Beacon documents using MiniLM and cosine similarity.

## Local setup on Windows

From the repository root in PowerShell, use Python 3.12.

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\.venv\Scripts\python.exe -c "import numpy, sentence_transformers; print(numpy.__version__, sentence_transformers.__version__)"
~~~

The import check requires no model download or credentials. See [progress](PROGRESS.md) and [architecture decisions](ARCHITECTURE.md).

## Run retrieval

~~~powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m backend.demo_retrieval
~~~

The first demo run needs access to sentence-transformers/all-MiniLM-L6-v2 or a cached copy. For offline use with cached weights, set $env:HF_HUB_OFFLINE="1" in PowerShell.

## Ask Project Beacon with Gemini

Run the setup above, then use PowerShell from the repository root. If you have no .env yet, copy .env.example to .env. Set GEMINI_API_KEY and GEMINI_MODEL privately in that file or in your environment. Environment variables take precedence. Use a Gemini model ID available to your account. Never commit .env.

~~~powershell
# Build the index once if it is empty
.\.venv\Scripts\python.exe -m backend.demo_vector_store
# Start the interactive session
.\.venv\Scripts\python.exe -m backend.demo_rag
~~~

Ask "When is the code freeze?" and type exit to quit. Each question sends the question and up to three retrieved passages to Gemini and may consume quota. Only use documents you can share. The CLI maps citations such as [S1] to source chunks. Check the cited text for accuracy.

Run .\.venv\Scripts\python.exe -m unittest discover -s tests for offline tests. Gemini responses are mocked.

## Preview GitHub data

From the project root in PowerShell, run this small read-only preview.

~~~powershell
.\.venv\Scripts\python.exe -m backend.demo_github Yash-R09/PulseAI --pages 1 --per-page 5
~~~

Replace Yash-R09/PulseAI with any OWNER/REPO. Public repositories need no credentials. For authorized access, set GITHUB_TOKEN in the process environment through your secret manager. This connector does not load .env. Avoid sharing CLI output containing private repository data.

The CLI prints JSON for issues, pull requests and milestones across all states. It defaults to one page of five items per endpoint. Choose 1 to 10 pages and 1 to 100 items per page. GitHub includes pull requests in issue pages, so filtering can leave fewer issues than requested. The preview does not sync to ChromaDB or call Gemini.

## Incremental GitHub sync

Run from the project root in PowerShell. The first command uses fictional records in a temporary database. The second reads GitHub and persists data locally.

~~~powershell
.\.venv\Scripts\python.exe -m backend.demo_sync
.\.venv\Scripts\python.exe -m backend.ingestion.sync Yash-R09/PulseAI --pages 3
~~~

Use OWNER/REPO and 1 to 10 pages of 100 records per type. Public access needs no token. The model must be cached for offline demos. Each run fetches bounded snapshots and reports inserted, updated, skipped and deleted sources plus newly embedded chunks. A partial fetch can update returned records but keeps unseen ones. GitHub data lives in github_minilm_v1 under the ignored Chroma directory. The Beacon CLI continues to query only static documents.

## Ask questions about a synchronized GitHub repository

From the project root in PowerShell, configure GEMINI_API_KEY and GEMINI_MODEL as above. The optional standalone setup script targets only Yash-R09/Beacon-Workspace. The offline preview requires no GitHub CLI. For actual creation install gh, authenticate as Yash-R09 and read the target visibility before confirming.

~~~powershell
.\.venv\Scripts\python.exe scripts/setup_beacon.py --dry-run
gh auth login --hostname github.com
.\.venv\Scripts\python.exe scripts/setup_beacon.py --apply
~~~

Type Yash-R09/Beacon-Workspace at the confirmation prompt only if you want the writes. A missing repository is created private. Existing visibility is retained. The script skips matching titles across open and closed issues and milestones. Renamed items can result in duplicates. It creates no commits.

For a private repository the connector needs a process environment token. The following uses the authenticated gh account without displaying the token. Skip the assignment for public repositories or if you already set GITHUB_TOKEN.

~~~powershell
$env:GITHUB_TOKEN = gh auth token --hostname github.com
.\.venv\Scripts\python.exe -m backend.ingestion.sync Yash-R09/Beacon-Workspace
.\.venv\Scripts\python.exe -m backend.demo_github_rag Yash-R09/Beacon-Workspace
~~~

Ask "What must happen before QA can approve the rollout?" Type exit to finish. The CLI reads the local snapshot only. Resync to refresh stale records or populate missing sync times. Only use content authorized for sending to Gemini. No GitHub credentials are needed for local retrieval. The original backend.demo_rag command still uses static documents.

## Compare traditional and agentic GitHub RAG

From the project root, configure GEMINI_API_KEY and GEMINI_MODEL as above. Use a model that supports structured JSON output. If the local repository snapshot is already fresh, skip the sync command. Private sync requires GITHUB_TOKEN.

~~~powershell
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\.venv\Scripts\python.exe -m backend.ingestion.sync Yash-R09/Beacon-Workspace
.\.venv\Scripts\python.exe -m backend.demo_agent Yash-R09/Beacon-Workspace "Is B-17 closed, and what else must happen before the Project Beacon rollout?"
~~~

The command runs two independent requests against one local snapshot. Traditional RAG searches once. LangGraph searches once and may add up to four searches in two rounds. Each search returns up to three chunks. A comparison may consume up to four Gemini requests including the baseline. Both paths send the question and retrieved passages to Gemini.

Read citations within each answer separately. The JSON trace shows executed queries, node timings and planner outcomes. A planner_failed entry means the graph used available evidence after a planning error. Trace queries can contain repository details. Timings include local runtime effects such as first model load. To use the baseline alone, run .\.venv\Scripts\python.exe -m backend.demo_github_rag Yash-R09/Beacon-Workspace.
