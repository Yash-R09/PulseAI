# PulseAI v1.0

[![CI](https://github.com/Yash-R09/PulseAI/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Yash-R09/PulseAI/actions/workflows/ci.yml)

**Ask a release question, inspect the evidence and see which GitHub records were checked live.**

A release decision can depend on a requirement in one issue, a blocker in another and a QA deadline in a milestone. A saved search can find the right blocker while showing yesterday's status. PulseAI combines semantic retrieval over a synchronized repository with read-only GitHub calls for current facts.

The included demo follows **Project Beacon**, a fictional CSV export release. Start with a question about B-21, ask whether it is still open, then inspect the resolved question, source timestamps and tool calls. Use [local kind](k8s/local/README.md#4-open-the-workspace-privately) for the reusable demo. The temporary Amazon EKS environment has been decommissioned.

[Setup and CLI guide](docs/guide.md) · [Architecture decisions](ARCHITECTURE.md) · [Verification history](PROGRESS.md) · [Frozen Beacon examples](docs/guide.md#frozen-beacon-evaluations-v1)

## How it works

```mermaid
flowchart TD
    UI["React workspace"] --> API["FastAPI"]
    API <--> Memory[("SQLite conversation context")]
    API --> Graph["LangGraph agent"]
    Graph <--> Model["Gemini planning and answers"]
    Graph --> Search["MiniLM semantic search"]
    Search --> DB[("ChromaDB snapshot")]
    Graph --> Tools["Validated read-only tools"]
    Tools -->|stdio MCP or direct| GH["GitHub REST API"]
    GH -->|manual sync| Sync["Chunk, hash and embed changes"]
    Sync --> DB
    Graph --> Check["Citation checks and safe fallback"]
    Check --> UI
    Graph --> Metrics["Sanitized operational metrics"]
    Metrics --> Traces[("SQLite traces")]
    Metrics -. optional .-> Cloud["LangSmith"]
```

| Component | What it does |
| --- | --- |
| Python 3.12, Sentence Transformers and ChromaDB | Indexes issues, pull requests and milestones. Content hashes let unchanged chunks reuse embeddings. Deletions require a complete scan. |
| LangGraph, Gemini and MCP | Plans follow-up searches, checks current issue details and fetches explicit lists. Each request allows up to five retrieval calls across an initial search and two follow-up rounds. |
| FastAPI and SQLite | Resolves follow-ups using bounded session history. Explicit preferences persist within a repository. |
| React, TypeScript and Vite | Shows live and snapshot citations, retrieval times, tool transport, latency, token usage and guardrail decisions. |
| Docker Compose, Nginx and GitHub Actions | Runs the local stack behind a loopback proxy and checks changes with automated tests and offline evaluations. |

The [traditional RAG baseline](docs/guide.md#compare-traditional-and-agentic-github-rag) and static Markdown demos remain available separately. The workspace uses the configured GitHub repository.

## Verified Amazon EKS demo

**Deployment, release and rollback succeeded. The AWS demo is offline.** PulseAI used continuous delivery with operator approval. GitHub Actions published private images, and a local operator approved each Deployment update.

```mermaid
flowchart TD
    CI["Protected main and required CI"] -->|Manual dispatch| GH["GitHub Actions"]
    GH -->|OIDC and temporary STS credentials| ECR["Private Amazon ECR"]
    OP["Local operator"] -->|Preview, approve or restore| API["Restricted EKS API"]
    subgraph Worker["One managed t3.medium worker"]
        UI["Nginx and React"] -->|/api| BE["FastAPI, LangGraph and MCP"]
    end
    API -->|Update Deployments| Worker
    ECR -->|Pull by digest| Worker
    OP -->|Loopback port-forward| UI
    BE --> STORE[("Four encrypted gp3 volumes")]
    BE --> EXT["GitHub and Gemini"]
```

| Stage | Observed result |
| --- | --- |
| Deploy | EKS 1.37 in Sydney (`ap-southeast-2`), five active add-ons and four PVCs requesting 6 GiB. Bootstrap indexed nine sources and nine chunks in 69 seconds. Agentic RAG, live MCP retrieval, citations, memory and repository isolation passed functional smoke tests. |
| Recover | The replacement backend was observed Ready at 15 seconds of Pod age. Memory and semantic retrieval survived without another bootstrap. |
| Release | [PR #1](https://github.com/Yash-R09/PulseAI/pull/1) passed CI. [Publishing run 51974693372](https://github.com/Yash-R09/PulseAI/actions/runs/51974693372) published both immutable commit tags. Server-side preview and operator-approved backend and frontend rollouts passed. |
| Roll back | The guarded helper restored both original `v1.0` digests. Conversation follow-up resolution worked. All four EBS volume identities stayed unchanged across recovery, release and rollback. |
| Clean up | The application, EKS cluster, worker, disks, VPC and private ECR repositories were removed. The local kind environment retained both Ready application Pods and all four original Bound claims. |

See the [verification record](PROGRESS.md#phase-6-delivery-and-rollback), [AWS rebuild prerequisites](k8s/eks/README.md#before-recreating-the-demo) and [release runbook](k8s/eks/phase6/README.md). Historical digests may be unavailable. Recreate the infrastructure, repositories and federation, restore the publishing variables, then republish and verify fresh digests before deploying.

## Run the demo

Use PowerShell from the repository root. Choose kind, Docker Compose or native setup. Each has its own data and model cache. Fresh GitHub syncs and live tools require access to the configured repository. If `Yash-R09/Beacon-Workspace` is unavailable, use a repository you can read and set the same scope for sync and chat. The [offline evaluations](#evaluation-and-verification) use frozen fixtures.

```powershell
git clone https://github.com/Yash-R09/PulseAI.git
cd PulseAI
```

### Local Kubernetes with kind

Use Docker Desktop in Linux container mode, kind, kubectl and PowerShell 7. For a **fresh** cluster, build from the repository root and load both images directly into the node.

```powershell
kind create cluster --name pulseai --wait 5m
docker build -f backend/Dockerfile -t pulseai-backend:v1.0 .
docker build -f frontend/Dockerfile -t pulseai-frontend:v1.0 ./frontend
kind load docker-image pulseai-backend:v1.0 pulseai-frontend:v1.0 --name pulseai
```

Follow the [local runbook](k8s/local/README.md#phase-23-infrastructure-commands-for-a-fresh-cluster) in order. Apply 00-04, use the masked Secret helper, then run 05 once to populate the model cache and GitHub index. Wait for completion before starting backend 06 and then frontend 07. Never run synchronization alongside the backend using embedded ChromaDB.

For an existing healthy deployment, go directly to the loopback forward and open [PulseAI](http://127.0.0.1:8080).

```powershell
kubectl --context kind-pulseai -n pulseai port-forward --address 127.0.0.1 service/frontend 8080:80
```

Nginx serves React and proxies `/api` through the backend ClusterIP Service on port 8000. One FastAPI Pod mounts four claims for ChromaDB, memory, traces and MiniLM.

**Observed on one kind node.** Both Deployments rolled out. Bootstrap took 37 seconds and verified nine sources and nine chunks. Live retrieval returned five open issues and three milestones with ten displayed references. After backend Pod replacement, conversation memory and semantic retrieval worked and all four volume identifiers stayed the same. See the [verification record](PROGRESS.md#local-kubernetes-verification) for query results and resource samples.

### Environment for Docker Compose and native runs

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Set `GEMINI_API_KEY` and an available `GEMINI_MODEL` privately in the root `.env`. Public GitHub reads can run without a token. Use a read-only `GITHUB_TOKEN` for authorized private access. The first sync downloads MiniLM and reads GitHub. Live chats can consume Gemini and GitHub quota. [Offline checks](#evaluation-and-verification) need no credentials.

### Docker

Start Docker Desktop in Linux container mode. Compose defaults to `Yash-R09/Beacon-Workspace` and MCP. Set `PULSE_MCP_REPOSITORY` before syncing to use another repository.

```powershell
docker compose config --quiet
docker compose build
docker compose run --rm --no-deps backend sh -c 'python -m backend.ingestion.sync "$PULSE_MCP_REPOSITORY"'
docker compose up -d --wait
Invoke-RestMethod http://127.0.0.1:8080/api/health
```

Open [the Docker workspace](http://127.0.0.1:8080). Only Nginx publishes a host port. Stop with `docker compose down` before repeating sync to prevent concurrent writes to embedded ChromaDB. The four named volumes retain the index, memory, traces and model cache. [Storage checks and model setup](docs/guide.md#local-docker-setup)

### Native Windows

Install Python 3.12 and Node.js 24. Set native GitHub credentials in the shell if needed. In the first terminal, run the following commands.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
$env:PULSE_MCP_REPOSITORY = "Yash-R09/Beacon-Workspace"
$env:PULSE_TOOL_MODE = "mcp"
.\.venv\Scripts\python.exe -m backend.ingestion.sync $env:PULSE_MCP_REPOSITORY
.\.venv\Scripts\python.exe -m backend.api.main
```

In a second terminal from the repository root, start the frontend.

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev
```

Open [the native workspace](http://127.0.0.1:5173) or [FastAPI docs](http://127.0.0.1:8000/docs). Stop the API before the next standalone sync.

## Questions to try

1. **What are the three release requirements for Project Beacon?** Check the cited requirement records.
2. **Which GitHub issue is B-21, and who owns it?** Compare the ticket reference with the GitHub issue number.
3. **Is it still open?** Stay in the same session and inspect the rewritten question and live lookup.
4. **List all open issues and all milestones.** Check the execution inspector for both live list tools and any incomplete scans.
5. **Can Beacon ship on schedule? Explain the blockers, QA impact and deadlines.** Review how well the answer connects the evidence.

## Evaluation and verification

| Check | Observed result | Interpretation |
| --- | --- | --- |
| Guarded offline regression | **44/44 passed** | Frozen fixtures, lexical search and mocked model responses. Zero provider calls. |
| Retrieval and facts | 58/58 expected records and 68/68 fact patterns | Counts across the mocked cases with applicable assertions. |
| Citation validation | 31/31 applicable responses | IDs resolved to available evidence. This check cannot establish factual entailment. |
| Selected Gemini fixtures | **2/2 passed automated checks** | Status had recall 1/1 and fact coverage 2/2. Readiness had recall 4/4 and coverage 4/4. Both require manual review. |
| Local release checks | 137 backend tests and 2 frontend tests passed | TypeScript and production builds passed for native and proxied API paths. |
| Hosted GitHub Actions | Passed in 2m 14s | One observed workflow run. The badge tracks main. |
| Docker | Application and backend health verified | A local trace summary recorded 4 requests and 7 successful tool calls. |
| LangSmith | HTTP 202 and exact trace ID match | A cloud dashboard run matched the exported UUID. |

The two Gemini runs used real model calls with frozen evidence. Readiness latency includes deliberate rate limiting. The offline evaluator flagged 30 answers for review. Pattern matches can miss paraphrases or accept a negated claim. These checks do not measure general model accuracy or establish a performance improvement.

After installing the native backend dependencies, run the credential-free checks from the repository root.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m evaluations --mode offline --variant guarded --json evaluations/reports/ci.json
.\.venv\Scripts\python.exe .github/check_evaluation.py evaluations/reports/ci.json
```

[Frontend tests and CI artifacts](docs/guide.md#continuous-integration) · [Scoring, baselines and optional Gemini commands](docs/guide.md#frozen-beacon-evaluations-v1)

## Security and observability

- **Scope and permissions.** The application binds tools to one repository, validates arguments and permits only approved reads. MCP runs as a local stdio child. If MCP fails, the agent reports the failure without silently switching transport.
- **Data flow.** GitHub records are untrusted. The application screens input, filters suspicious instructions and redacts supported sensitive patterns. Gemini receives the question and selected evidence for live model calls. Unknown citations trigger at most one repair attempt before a safe fallback.
- **Local storage.** Session labels organize conversation context and provide no authentication. Keep databases, caches and credentials private. Only use this demo on a trusted machine. Never put keys in Vite variables.
- **Diagnostics.** Each request gets a trace ID. Local SQLite traces store operational metrics, including tool outcomes and provider-reported token counts when available. Run `docker compose exec backend python -m backend.observability` for a summary.

**LangSmith is disabled by default.** The verified external agent uses the following settings. For your own deployment, use the endpoint and registered agent supplied by your LangSmith workspace.

```dotenv
PULSE_LANGSMITH_ENABLED=false
LANGSMITH_ENDPOINT=https://aws.api.smith.langchain.com
LANGSMITH_AGENT_ID=pulseai
LANGSMITH_AGENT_ENVIRONMENT=local
```

To opt in, supply a Tracing Only key through `LANGSMITH_API_KEY`, set the workspace UUID for a multi-workspace key and change the PulseAI flag to true. Remove legacy project settings. Leave automatic tracing off. Explicit export sends sanitized operational metadata with empty inputs and outputs. [Verification and troubleshooting](docs/guide.md#verify-metadata-only-export-in-docker)

## Known limitations and next steps

- The single backend has brief downtime during replacement. Local kind volumes can be lost on cluster deletion. There is no public authentication layer. The single-worker EKS recovery test did not demonstrate high availability. Resource samples were not load tests. Exact downtime and final AWS charges were not measured.
- A broad semantic question returned insufficient evidence. One successful narrower query cannot establish general coverage. The recorded resource samples do not measure capacity under load.
- Snapshots age between manual syncs. Live scans have pagination limits, and partial scans cannot establish complete counts.
- A response may repeat facts or omit how a blocker affects QA and rollout. The next evaluation step is manual synthesis review and independent verification on the five reserved cases.
- Pattern-based guardrails can miss sensitive data or block benign phrasing. Expand adversarial and benign test coverage before broader use.
- Public or multi-user deployment would require authentication, authorization, storage isolation and retention policies.
