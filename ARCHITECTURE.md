# PulseAI v1.0 architecture decisions

See the [system diagram](README.md#how-it-works) and [setup guide](docs/guide.md). PulseAI is a single-user application. Local kind remains the reusable environment after the private EKS demonstration was decommissioned. The following decisions describe its components and the independent retrieval baselines.

## Runtime boundaries

The browser calls FastAPI through Nginx in Docker or Kubernetes, or a native loopback origin. FastAPI binds repository scope, resolves conversation context and invokes the LangGraph agent. GitHub synchronization runs separately while the API is stopped. Semantic retrieval reads the saved index. Direct and MCP tools fetch current issue and milestone data on demand.

SQLite stores conversation context and operational metrics separately. The local user controls preferences. Session labels organize history within a repository and do not authenticate users. External tracing defaults to off.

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

Each invocation initializes a fresh WorkflowState. Initial retrieval uses scoped Chroma search. Follow-ups use the read-only dispatcher below. The repository comes from the caller and cannot be selected by the model. The graph also filters returned metadata before sharing evidence with Gemini. The first occurrence of each chunk ID determines its position in the combined evidence.

After initial retrieval, an empty result goes straight to the shared insufficient-evidence response. Otherwise Gemini returns structured lists of missing facts and typed tool calls validated by Pydantic. The application normalizes case, whitespace and terminal question punctuation, rejects repeats and accepts at most two calls per round. A conditional edge stops after two follow-up rounds or five total search calls. Planning errors, missing gaps or no usable queries route to generation using the evidence already collected.

Traditional RAG remains callable without LangGraph. The graph calls the same answer_from_hits function once, assigning IDs after deduplication and checking citations without an additional search. Final generation errors remain visible to the caller. The ephemeral trace contains node names, elapsed milliseconds, routing outcomes and executed searches. It excludes raw planner responses, evidence bodies and hidden reasoning. No checkpoint or background sync is used.

## Read-only tool selection

Gemini proposes calls using a structured schema. Strict Pydantic validation rejects unknown names, extra fields and arguments that do not match the selected tool. Python dispatches only the four registered functions. The application binds OWNER/REPO independently. Local and live evidence carry origin and UTC retrieved_at. Snapshot evidence also carries synced_at. The baseline remains independent of the tool layer.

- semantic_search takes a query and searches three local chunks.
- get_issue_by_reference scans both issue states. A project key matches a title token or exact label. Numeric lookup requires an explicit #number in the question. Multiple matches are marked ambiguous.
- list_open_issues and list_milestones require empty arguments. Live calls use up to three pages of 30 entries each. The connector excludes pull requests from issues. Summaries count distinct matches and at most ten detail rows enter context.

The five-call limit counts tool attempts including failures. A paginated tool can make several HTTP requests. The graph suppresses duplicate calls, uses separate IDs for local and live observations and instructs generation to prefer live status. Incomplete scans return deterministic cited summaries with observed counts and unknown totals. Tool failures retain available evidence with a warning. Traces include sanitized arguments, success and duration without raw exceptions or headers.

## Live issue answers and deadline precision

A successful tool call previously always returned to planning when budget remained. A later failure was indistinguishable from malformed JSON, schema errors or an SDK failure. The trace now reports a fixed category and the number of preceding calls, without model output or exception details. The earlier failure cannot be attributed to a specific category retroactively.

A complete unique reference lookup exposes the reference, issue number, status, title, URL, repository, source ID, retrieval time and available update and closure times. Live observations supersede matching local chunks by source ID, URL or record type and number within the selected repository. A simple issue identity/status question ends after a unique lookup with a deterministic cited sentence. Compound questions retain the verified fact even if the second plan or final generation fails. Partial and ambiguous scans cannot establish a unique reference.

The fixture encodes its intended calendar date using a timestamp for the API. That value does not confirm an exact deployment time. Milestone normalization retains the calendar date and labels its precision. Setup previews display dates only. Generation instructions distinguish proposed schedules from verified times. The output guard replaces common clock expressions in answers citing dated milestones with the supported dates. This conservative text check may omit other details on the same line. Resync to update legacy local milestone metadata.

## Final citation mapping and recovery

Select evidence for the answer, suppress superseded snapshots within the repository and deduplicate by repository and chunk ID. Assign contiguous S1 through Sn once. IDs are local to one answer. The traditional and agentic paths can assign different IDs to the same URL.

The generator receives the exact allowed IDs and corresponding rows. Its prompt uses only available citation tokens. Invalid brackets, unknown IDs and missing citations have separate diagnostic categories. Reject the entire invalid draft. Allow one fresh generation using the same evidence and error category, with no additional retrieval. If that fails, show a labeled list of source metadata with application-generated citations. Revalidate final references after formatting. Valid IDs alone do not prove factual support.

Complete list results carry the IDs of included records and the number observed. For straightforward listing requests, render the requested summaries and member records directly when every detail is present. Cite the summary for the total and each row for its details. Keep date-only milestone precision. Partial scans cannot supply totals. Baseline and agent generation errors are handled independently by the comparison CLI.

## Required live reads for plain lists

The graph recognizes explicit open-issue and milestone inventories before interpreting a planner stop. It reserves up to two validated list calls in the first follow-up round. Only missing calls are scheduled. The same repository-bound dispatcher and execution budgets apply. Requests for analysis, references and filtered subsets stay with the planner.

A complete response renders cited rows and counts directly. The renderer distinguishes a successful empty scan, an incomplete scan with an unknown total, capped details and failed access. No snapshot substitutes for unavailable live lists. The date precision note is an application limitation and carries no source citation. Generated replies that echo known instruction phrases go through strict validation and the existing single repair attempt.

## Independent local MCP boundary

The official Python MCP SDK 2.0.0 carries messages over child-process stdin and stdout. No socket listener or LangGraph connection is involved. The demo client starts the local server with the same Python interpreter and project root, initializes the session, checks the advertised allowlist and invokes one read. The SDK supplies its standard platform environment allowlist. Application additions are PULSE_MCP_REPOSITORY and optional GITHUB_TOKEN only. No Gemini settings or .env files are loaded by these modules.

The operator configures one OWNER/REPO per server process. Missing or invalid scope fails startup. The server captures that scope before processing requests. Only get_issue_by_reference, list_open_issues and list_milestones are exposed. Descriptions and JSON Schemas derive from the existing tool registry. The server independently validates each call and delegates to the existing dispatcher. Read-only annotations are descriptive. The explicit allowlist and strict argument validation enforce the boundary.

The server bounds each lookup at 35 seconds and the client bounds the session at 45 seconds. Blocking HTTP runs in a worker thread with the existing connector timeouts. Server cancellation may leave an in-flight read finishing in that thread. The client closes the subprocess on exit and suppresses raw child diagnostics. Returned GitHub text is untrusted data. Protocol tests replace HTTP inside the child process while exercising actual local pipes, initialization, discovery and tool calls.

## LangGraph transport selection

The caller selects direct (default) or mcp for one agent invocation. The model cannot choose transport or scope. Traditional RAG stays local. Both agent modes use local semantic search and the same deterministic routing, two-round limit, five-call budget, evidence selection and citation validation.

RequestClient opens the standalone SDK client lazily on the first MCP read. An AnyIO blocking portal keeps the async session on one event loop while synchronous graph nodes run. One exit stack owns the session and portal. The graph closes them in a finally block, including on generation failure. A local-only request starts no child.

Before invoking a read, the client checks the validated tool arguments, configured repository and exact discovered allowlist. On return it checks the envelope and row repository, identifiers, live origin, retrieval time presence, record type and canonical GitHub URLs. Invalid batches are rejected before evidence merging. Startup, discovery, timeout, disconnect and scope failures disable further MCP traffic for this request. A tool-level error can still permit the other approved read on the same session. No direct retry is allowed. Initialization and discovery share a 15-second timeout, individual calls have a 40-second timeout and standalone demos retain the 45-second outer timeout.

Per-call trace entries carry transport, elapsed milliseconds, success and sanitized error code. First-call timing includes process startup. No trace includes raw protocol errors or authorization headers.

## SQLite conversation context

MemoryStore binds a normalized repository and a digest of a case-sensitive local session label. The label is an organizational key for a single user, with no authentication or access control. SQLite lives outside Chroma under the Git-ignored backend/data/memory directory. The standard library provides storage without a new dependency.

Each completed turn retains a fixed intent and up to eight validated references or known topics from the user's resolved question. The database has no free-text question, answer, credential, tool payload or retrieved instruction column. Entries are pruned on open and insertion within the repository/session scope. The configurable window is 1 to 50 turns, default 6. The history is a summary rather than a transcript.

Deterministic rewriting resolves common pronouns, repeated list requests and explicit follow-up issue keys. Missing or ambiguous context asks for clarification. Every resolved question enters the existing agent as a fresh request with unchanged transport, repository scope, budgets and citation checks. Memory records never become evidence. A previous status cannot establish a current fact.

Only explicit CLI commands or API preference operations write or remove preferences. Repository-wide settings are limited to detail (concise/detailed) and sources (compact/full). Detail selects a fixed generation style, including during citation repair. Sources affects local display only. Clearing a session leaves preferences intact. Forgetting a preference is independent of turn pruning.

### Single-issue status checks

After reference resolution, simple identity or status questions with one issue key or number require one live lookup through the configured transport, even after an empty local search or planner stop. The lookup uses the reference in the question and counts against the existing budget. Only a unique match from a complete live scan supplies the deterministic answer. Missing, ambiguous, partial or failed results leave the status unverified. Compound questions retain normal planning.

Citation validation rejects responses containing only citation tokens, whitespace and punctuation. Generated responses use the existing single repair attempt and evidence fallback. The compact display setting only changes source metadata.

## Local FastAPI boundary

One Uvicorn process binds to IPv4 loopback. Startup validates one configured repository through the existing MCP contract and selects mcp (default) or direct. Clients cannot override either through chat. Host and CORS allowlists limit browser access. There is no authentication or tenant isolation.

The CLI and API call the same conversation service. The agent retains its local semantic search, per-request MCP lifecycle, two follow-up rounds, five-call ceiling and citation checks. Synchronous routes run in worker threads. A process-local lock serializes chats and history clears to protect conversational ordering and shared model use. Health runs independently on the event loop. The lifespan opens and closes one Chroma store off the event loop. MiniLM retains its existing lazy cache.

Each SQLite connection stays on one worker. API chats use the default six-turn window. History reads and preference operations use the maximum window to preserve longer CLI histories. Preferences remain repository-wide. API citations include structured metadata regardless of the CLI display preference.

The response schema exposes cited metadata and node and tool diagnostics. It omits raw tool data, call arguments, planner prompts and internal state. Validation failures omit submitted values. Chat screens configured GitHub and Gemini secrets and recognized credential patterns before returning content. Latency measures time inside the chat handler including its lock wait. The health endpoint does not probe GitHub or Gemini.

## React workspace boundary

Vite serves the React and TypeScript client on IPv4 loopback port 5173. Plain CSS handles the desktop sidebar, mobile drawer and native inspector dialog. Icons and fonts are bundled locally. VITE_API_URL accepts a loopback HTTP origin. The client sends only a session label and question to chat. FastAPI owns repository scope, tool transport, credentials, budgets and evidence validation.

The UI reads /health on connection and refresh. History and preferences load from the server on session changes. React keeps the session list, full messages and per-turn traces in page memory. Reopening a label after reload restores server-side context and structured summaries. There is no transcript or session-list endpoint. Preference changes use PUT and returning to Default uses DELETE. Clearing history requires confirmation.

Answers and titles render as React text. Only matching citation IDs with HTTPS GitHub issue, pull request or milestone paths inside the configured repository become links. Other references remain plain text. The inspector shows returned node and tool timings and separates generation mode from transport. Browser-local timestamps identify when live or snapshot evidence was retrieved.

## PulseAI answer coverage

The previous three-chunk snapshot search could omit numbered requirement issues. A stopped plan could skip a live issue lookup, and a broad list shortcut could discard the analytical parts of a question. These are reproducible failure paths. The original live model decisions were not captured.

Requirement searches use up to 12 scoped chunks within one retrieval call. This bounded sample can include closed requirements and does not prove repository-wide completeness. The agent recognizes requested topics and reserves existing follow-up slots for current ticket lookups or release reviews. A release review reads open issues and milestones, then checks missing issue references from live milestone descriptions within the same two-round, five-call budget. Missing from an open list does not imply closed.

Only narrow inventory and identity questions bypass generation. Compound prompts ask for each topic. The final check supplements missing numbered requirements, live ownership, blocker states, QA conditions and milestone dates from the selected evidence. GitHub assignees take precedence over explicitly attributed ownership in issue descriptions. Unsupported aspects are flagged. All added facts use the final source mapping and pass citation validation. These checks are heuristic and do not verify the truth of generated prose.

The chat message pane scrolls independently. The composer occupies its own non-shrinking row with space below the final citation, including at mobile widths.

## Operational observability

The agent boundary allocates a UUID and a context-local accumulator. Existing graph events populate a separate allowlisted projection with fixed categories and numeric measurements. No free-text arguments cross the persistence or export boundary. The provider wrapper counts actual generate_content attempts, including planner and repair calls, without additional requests. Missing usage remains unknown independently for each token direction. Citation validity describes the final references only. Initial errors, repair attempts and evidence fallbacks remain distinguishable.

Each invocation writes one JSON record in a separate SQLite transaction. The API defers publishing until after releasing the chat lock. Request time includes waiting for that lock and memory work. Agent time includes graph execution and MCP cleanup. CLI request time equals agent time. Timings exclude telemetry I/O and HTTP serialization. Synchronous optional export may add client-visible latency. The summary uses nearest-rank p95 across stored requests. Local storage has no automatic retention policy.

Automatic LangSmith graph tracing is disabled inside the invocation. Explicit export uses the installed LangSmith SDK with runtime enrichment and batching disabled, empty inputs and outputs, and the same sanitized record as local storage. Each sink fails independently. There is no export retry queue. Each opted-in run uses one synchronous SDK create_run with matching run and trace UUIDs. A request-local HTTP session accepts only POST /runs at the selected LangSmith cloud endpoint and disables redirects. It observes the HTTP status before SDK error handling, including ignored conflicts. No project lookup, trace read-back, background queue or manual flush is required. The client and session close after the attempt. The root dotted_order combines the UTC start timestamp and the run UUID. Uvicorn receives fixed diagnostic categories, HTTP status when available and a trace ID. Rejection hints use a fixed vocabulary, inspect at most 8 KiB and emit at most 120 characters without copying server values. A 2xx receipt does not confirm indexing. The local traces database is separate from conversation memory and model storage.

The backend uses the public LangSmith 0.18.2 agent_address factory and passes the resulting address to Client.create_run. The SDK serializes the registered PulseAI destination as lrn:agents/pulseai/environments/local. Compose supplies the AWS endpoint and both address components and omits the old project variable. An explicit project would take precedence over an ambient address. The exporter only sends a project name when neither address component is configured. Invalid addresses fail locally without switching destinations. The Tracing Only key is used for ingestion only.

## Layered agent guardrails

The chat service rejects recognized sensitive input before rewriting. The agent checks the resolved question before creating an MCP session or retrieving evidence. Blocked policy requests return a fixed refusal and skip memory writes. Only validated intent summaries and references from accepted questions can enter conversation memory.

Snapshot and live reads are bound to the application repository. Source metadata and supplied GitHub URLs must agree with that scope. Evidence is copied and screened before planning, coverage checks, generation and deterministic rendering. The traditional pipeline also screens retrieved documents. Suspicious segments are removed while adjacent factual sentences can survive. Screening does not mutate the source index.

Authorization is independent of instruction detection. The planner's typed schema forbids extra fields. Python revalidates proposed calls and dispatches only registered read-only tools. The model cannot provide repository arguments. The MCP client and server enforce their separate allowlist, repository configuration and result checks. Direct GitHub reads remain GET-only. Filtering cannot prevent all unwanted combinations of approved reads within the existing budget.

Generated citations are checked before redaction. The final answer must still pass citation validation after screening. Existing single-repair and evidence fallback limits apply. The API withholds a response if a secret survives screening or a cited title is entirely redacted. No classifier or additional Gemini invocation is used.

Operational traces accept only enumerated guardrail triples and deduplicate them per invocation. No matching fragments or raw exceptions enter guardrail telemetry. These events document screening decisions, not proof that all sensitive content was found. User input is still visible to the originating browser and the ephemeral CLI debug trace can contain accepted queries.

## Versioned Beacon evaluations

Run the evaluation harness as a separate, sequential CLI process. Temporary mocks are process-wide and must never be installed in a serving process. The runner replaces the search store, GitHub snapshot boundary and offline Gemini transport. It reuses the existing traditional pipeline, conversation service, guarded graph, typed direct tools and citation validator. The HTTP API and MCP transport have separate integration tests. The harness never disables production guardrails to construct a comparison.

Each case receives a fresh copy of the frozen records. Only the injected case sees its synthetic content. Follow-ups use explicit prior summaries. SQLite memory and traces live in a temporary directory. LangSmith export is off. Offline mode isolates credential configuration, denies Python socket connections during execution and uses a generic stop plan and extractive generator with no access to expected assertions. Gemini mode retains fixture retrieval and caps and spaces provider calls across cases. Neither mode reads the user's index.

Retrieval recall counts unique expected fixture IDs returned across tool attempts before generation. Synthetic list summaries do not count as records. Case assertions are regex matches grouped by expected source. Support requires the match in the cited record and on the answer line with its valid ID. The checks do not establish entailment. Required tool checks count action names, while execution totals include repeats and failed attempts. Traditional runs only require the local action. False positives count benign cases rejected by input policy. Expected tool failures pass only when the failure is observed and the answer acknowledges missing information. Reports distinguish skipped variants, unavailable measures and failed assertions. Timing and live provider usage vary. The five held-out cases are excluded from default development runs.

## CI execution boundary

A single Ubuntu job shares the root Python virtual environment between the full unittest suite and the browser fixture, which launches FastAPI from that path. Install CPU PyTorch before the backend requirements. Cache pip and npm downloads by their dependency files. Rebuild installed environments on each run. Checkout uses read-only contents access without persisted credentials.

The evaluation CLI supports exploratory comparisons with failures and skips. A separate CI validator requires the complete Beacon v1 development ID set exactly once, guarded offline passes and zero provider calls. Upload only the generated ci.json for 14 days, including on validation failure. Keep live providers, held-out cases, production data and local trace databases outside the workflow.

## Local container boundary

Compose uses the project bridge network for service DNS and retains outbound access for model setup, GitHub, Gemini and optional sanitized export. Only Nginx publishes a port, bound to 127.0.0.1:8080. A Node 24 stage builds the locked frontend with the exact same-origin prefix /api. Nginx strips that prefix, resolves the backend service through Docker DNS and passes the validated loopback hostname through to FastAPI. Both servers reject unknown hosts. The native Vite origin and FastAPI host checks remain unchanged.

The Python 3.12 image uses CPU PyTorch, existing requirements and a non-root user. A single Uvicorn worker listens on the container interface. The existing Python MCP child still communicates over stdio. Compose waits for FastAPI health before starting Nginx and probes the proxied health route separately. Neither probe reads live providers.

Build contexts allow only source, dependency files, static assets and frozen fixtures. Runtime provider configuration is limited to the backend. Named volumes hold Chroma, SQLite conversations, SQLite operational traces and the Hugging Face cache. Initialize and resync with one-shot backend containers while the API is stopped to preserve single-process access to embedded Chroma. Host development data stays separate. The application remains a local single-user demo without authentication.

## Local Kubernetes deployment

The `pulseai` namespace runs on one kind node. A loopback port-forward reaches the frontend Service on port 80. Nginx serves React and uses the mounted `pulseai-nginx` configuration to strip `/api`, preserve the accepted host and proxy to `backend:8000` via Service DNS. Both Services are ClusterIP. The backend runs FastAPI with local MCP subprocesses over stdio. No public authentication layer is present.

### Initialization and storage

Run the single-worker `pulseai-bootstrap` Job before the backend. It loads MiniLM, checks for 384 dimensions, syncs the configured repository, checks scan completeness and verifies the reopened index. It uses the optional GitHub token only. The backend also requires the Gemini key from `pulseai-secrets`. The frontend receives neither. LangSmith stays disabled in `pulseai-config`.

The standard StorageClass binds claims on first consumer. Bootstrap mounts ChromaDB (2 GiB) and the model cache (2 GiB). The backend mounts both plus separate SQLite memory and trace claims (1 GiB each). Both Python workloads use UID, GID and filesystem group 10001. Pod replacement preserves these volumes within the cluster. Cluster deletion can destroy them.

### Availability and updates

- Keep one backend replica with `Recreate` and a 270-second termination grace period. Stop it and wait for Pod termination before any resync. ReadWriteOnce still allows multiple Pods on the same node, so it cannot guarantee exclusive access to embedded ChromaDB.
- Backend startup, liveness and readiness use `/health`. Frontend startup and liveness check `/`. Readiness checks `/api/health` so the frontend can lose readiness during a backend outage without requiring an Nginx restart. All probes send `Host: localhost`. Health success does not test inference, credentials or retrieval quality.
- Frontend rolling updates allow one surge Pod and zero unavailable Pods. Restart the frontend to pick up a changed Nginx subPath mount. Backend replacement briefly interrupts service. See the [kind runbook](k8s/local/README.md) for rollout and recovery.

## Verified EKS deployment boundary

The Sydney EKS 1.37 deployment used one managed Amazon Linux 2023 t3.medium worker. Five managed add-ons were ACTIVE and Metrics Server supplied resource samples. The EKS templates pin ECR digests. They reuse the kind namespace, ConfigMaps, Nginx proxy, ClusterIP Services, probes and resource settings. The operator accesses the frontend through loopback port-forwarding. The cluster design retains private API access and limits the public API to the approved operator CIDR.

The 69-second Job populated the MiniLM and ChromaDB volumes. The backend mounts those and two additional claims for SQLite memory and traces. The four encrypted gp3 claims request 6 GiB. First-consumer binding keeps each EBS volume in its consumer's zone. Keep a single Recreate backend and exclude concurrent synchronization. A replacement Pod reused the same claims and disks without bootstrap. Both memory and semantic retrieval survived. This verifies Pod replacement only. Worker loss can delay reattachment and a zone outage requires a separate recovery plan.

### Release and rollback boundaries

The [AWS architecture diagram](README.md#verified-amazon-eks-demo) shows the temporary deployment. Protected main required CI. A manually dispatched workflow checked the exact commit and verified the immutable repository and reusable workflow identities. GitHub OIDC and a restricted IAM role supplied temporary STS credentials for private ECR publication. No permanent AWS access keys were stored in GitHub. The publisher had no EKS deployment permission.

This was continuous delivery with operator approval. The [local helper](k8s/eks/phase6/release.ps1) verified the EKS context and image digests, recorded prior references privately and previewed the changes server-side. The operator approved the backend and frontend updates separately. The guarded rollback restored both original `v1.0` digests. Neither operation replaced the four EBS volumes. Image rollback cannot reverse database writes.

### Environment lifetime

The operator removed the AWS workloads, cluster, worker, storage, network, ECR repositories and dedicated publishing role. The operator verified deletion of the GitHub OIDC provider in AWS. Local kind uses independent images and volumes. A future deployment needs [fresh infrastructure and verified image pins](k8s/eks/README.md#before-recreating-the-demo). The [verification record](PROGRESS.md#phase-6-delivery-and-rollback) documents individual observations. Single-node recovery does not establish high availability, and the resource samples do not measure capacity under load.
