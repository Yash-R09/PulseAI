# PulseAI progress

## Phase 6 delivery and rollback

The operator completed the following checks on the temporary Sydney deployment. Each duration is a single observation.

| Stage | Verified result |
| --- | --- |
| Protected main | CI was mandatory. [Pull request #1](https://github.com/Yash-R09/PulseAI/pull/1) passed CI in 1m 57s. |
| Federation | GitHub OIDC inspection succeeded in 10 seconds. The exact immutable repository subject and reusable workflow identity were verified. A restricted IAM role issued temporary STS credentials. No permanent AWS access keys were stored in GitHub. |
| Publish | [Actions run 51974693372](https://github.com/Yash-R09/PulseAI/actions/runs/51974693372) succeeded in 3m 4s for [commit b218cb2](https://github.com/Yash-R09/PulseAI/commit/b218cb2444c95be82a1b7abe9cb607024290d74a). Both private ECR repositories received immutable `sha-b218cb2444c95be82a1b7abe9cb607024290d74a` images. |
| Deploy | The server-side preview passed. The operator approved and completed the backend rollout followed by the frontend rollout. This was continuous delivery with manual deployment approval. |
| Post-release | MCP retrieval took 8.10 seconds with two retrievals, one Gemini call, zero tool failures, valid citations and no fallback. |
| Rollback | The guarded helper restored both original `v1.0` image digests. All four EBS volume identities stayed unchanged during release and rollback. Conversational reference resolution succeeded in 7.75 seconds after rollback. |

## AWS decommissioning

- Deleted the application workloads and all four application EBS volumes, the EKS control plane, the EC2 worker and its root volume, and the dedicated VPC.
- No active PulseAI CloudFormation stacks remained. No cluster-specific CloudWatch log groups were found. Both ECR repositories and their images were deleted.
- Removed GitHub publishing variables and the dedicated publisher IAM role and inline policy. **The operator verified deletion of the GitHub OIDC provider in AWS.**
- Preserved local kind with both application Pods Ready and the original four PVCs Bound. This is the reusable demonstration environment.

Exact downtime and final AWS charges were not measured. Follow the [rebuild checklist](k8s/eks/README.md#before-recreating-the-demo) before any future cloud release.

## Amazon EKS deployment and recovery

Operator-reported live observations from the Sydney deployment. These results describe the verification window only.

| Check | Observation |
| --- | --- |
| Infrastructure | `ap-southeast-2`, Kubernetes 1.37, one managed `t3.medium` worker running Amazon Linux 2023. VPC CNI, CoreDNS, kube-proxy, EKS Pod Identity Agent and EBS CSI driver were ACTIVE. Metrics Server was operational. |
| Workloads | Backend and frontend each reached 1/1 Ready. Bootstrap completed in 69 seconds with 384-dimensional MiniLM embeddings, 9 indexed sources and 9 chunks. |
| Storage | Four encrypted gp3 PVCs requested 6 GiB in total. |
| Application | Agentic RAG and citation smoke tests passed. Live MCP retrieval returned 5 open issues, 3 milestones and 10 source references. Conversation memory and semantic retrieval worked. |
| Repository isolation | Functional smoke test passed. One execution took 3.15 seconds, including 34.71 ms for semantic search. It recorded 2 Gemini calls, zero tool failures, valid citations and no fallback. |
| Recovery | The original backend Pod was deleted. Its replacement was observed Ready at 15 seconds of Pod age. Frontend readiness recovered. All four PVC identifiers and their EBS volume identifiers were unchanged. Memory and semantic retrieval survived without another bootstrap run. |

| Metrics Server sample | Memory | CPU |
| --- | ---: | ---: |
| Node baseline | 648 MiB | 5% |
| Node after deployment | 1648 MiB (50%) | 5% |
| Backend | 441 MiB | Unreported |
| Frontend | 3 MiB | Unreported |

Pod age does not establish outage duration. Samples do not establish capacity under load. This single-worker test did not exercise node or zone loss, high availability or comprehensive security. Valid citations alone do not establish factual accuracy.

## Local Kubernetes verification

The following observations come from the completed live run on one local node. The offline checks below did not rerun bootstrap or contact the cluster.

| Check | Observed result |
| --- | --- |
| Cluster | kind cluster `pulseai`, context `kind-pulseai`, Kubernetes server v1.37.0 and kubectl client v1.36.1. Both Deployments rolled out successfully. |
| Images | Backend 2.03 GB and frontend 63.8 MB, both loaded and verified inside the kind node. |
| Bootstrap | Job completed in 37 seconds. MiniLM returned 384 dimensions. Complete GitHub scans covered issues, pull requests and milestones. Six issue records and three milestone records were indexed. Nine sources and nine chunks were verified. |
| Live tools | Five open issues and three milestones with ten displayed source references. Repository isolation was tested with an unrelated repository. B-21 and a conversational follow-up resolved successfully. |
| Semantic query | `semantic_search` succeeded in 19.44 ms. Total response latency was 1.91 seconds with one retrieval, two Gemini calls, zero tool failures, valid citations and a generated response without fallback. A previous broader query returned insufficient evidence. |
| Recovery | After intentional backend Pod deletion, Kubernetes created a replacement observed Ready at approximately 15 seconds of Pod age. This does not measure the exact outage. The frontend temporarily became unready and recovered. Conversation memory survived, semantic retrieval worked again and all four PVCs retained their original volume identifiers. |

### Resource observations

| Scope | Measurement |
| --- | --- |
| Backend working set sample | 485.1 MB |
| Maximum sampled frontend memory | 14.34 MB |
| Backend container lifetime peak accounted memory | 557420544 bytes (531.6 MiB) |
| Entire local kind node | 2.281 GiB memory |

These measurements have different scopes and collection windows. They provide no load test or production capacity estimate. A successful query with valid references does not establish answer accuracy or broad retrieval coverage. The single backend incurred brief downtime. Local storage may be lost on cluster deletion. There is no public authentication layer and the kind measurements cover local execution only.

### Local regression checks

Passed 137 backend tests, both frontend tests, TypeScript checks and production builds for the default URL and `/api`. The guarded offline evaluation passed 44/44 mocked cases with no provider calls. This checks regression behavior only.

## v1.0 verification | 24 December 2026

- [x] Local release checks passed for 137 backend tests, 2 frontend tests, TypeScript, native and proxied production builds, dependency consistency and Compose configuration.
- [x] The guarded offline run passed 44/44 mocked cases with zero provider calls. The JSON report passed the CI completeness check.
- [x] Both selected Gemini fixture reports passed automated checks. Status and readiness still require manual review. These two observations do not estimate general accuracy.
- [x] Live checks verified Docker application and backend health, 4 recorded requests and 7 successful tool calls. LangSmith returned HTTP 202 and the dashboard showed the exact matching trace ID.
- [x] A hosted GitHub Actions run passed in 2m 14s. This run predates the v1.0 commit.

Earlier entries describe the results and blockers at each development stage.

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

## Follow-up milestones

- [x] Added retrieval and citation checks against frozen fictional Beacon records.
- [x] Integrated opt-in MCP transport for LangGraph GitHub reads.
- [x] Added layered guardrails, local metrics and optional metadata export.

## Traditional RAG

- [x] Added Gemini generation, evidence prompts, citation checks, CLI and configuration template.
- [x] Passed 15 offline tests. A separate cached MiniLM and Chroma check mapped mocked [S1] to deadlines.md#1.
- [x] Verified a live Gemini answer in the GitHub RAG demonstration below.

## Read-only GitHub connector

- [x] Added bounded issue, pull request and milestone previews with stable IDs, metadata and optional token authentication.
- [x] Passed all 21 offline tests, including six mocked GitHub tests covering pagination, filtering, CLI output, authentication, limits and failures.
- The early standalone preview hit WinError 10013. Later live GitHub sync and MCP checks are recorded below.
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

## Read-only tools

- [x] Committed the verified pre-tool workflow separately as d2ec7a5.
- [x] Added typed dispatch for local search, live issue references, open issues and milestones. Kept the two-round and five-call limits.
- [x] Passed 50 offline tests and pip check. An offline CLI exercise used cached MiniLM, temporary Chroma, mocked GitHub and mocked Gemini. B-21 matched fixture issue #5. Snapshot and live citations were displayed separately.
- [x] Verified tool routing and citations in the live listing below.

## Live observations and issue lookup fixes

- [x] One user-reported multi-tool comparison. Traditional RAG reported 1 of 5 open issues and 2 of 3 milestones in 2.81 seconds. Agentic RAG reported all 5 open issues and all 3 milestones in 9.83 seconds. This single run does not establish a general accuracy or latency advantage.
- [x] In a separate B-21 lookup the live tool resolved issue #5, but the answer omitted status. The previous planner_failed marker did not retain the cause. Added safe failure categories and direct cited issue answers.
- [x] All 55 offline tests passed, including conflicting status, planner and generation failures, incomplete answers and milestone precision. Verified setup preview in dry-run mode only.
- [x] Single user-reported live B-21 verification. Issue #5 was correctly reported open in 2.23 seconds overall. Deterministic generation took 0.03 ms.

## Citation reliability

- [x] Investigated the live multi-tool citation error. The old message combined malformed brackets and unknown IDs. No rejected response was available to distinguish them. No stale-ID gap was reproduced.
- [x] Unified source numbering after live replacement and deduplication. Added strict validation, one repair per generated answer, cited fallback records, deterministic complete lists and independent CLI error handling.
- [x] Passed 60 offline tests and pip check. The multi-tool fixture rendered five issues and three dated milestones with ten verified references including two summaries. The agent used no final Gemini call for this fixture.
- [x] Verified the live multi-tool question after the routing fix.

## Required live listings

- [x] Reproduced the planner stop after semantic search. Explicit inventory requests now reserve their scoped live calls even if the planner stops or fails. Complete rows use deterministic citations. Incomplete, capped and unavailable results are labeled.
- [x] Added a baseline preview notice and checks for generated application instruction echoes.
- [x] All 67 offline tests and pip check passed. Regression cases cover each list individually, both together, failed and partial reads, an empty snapshot, and planner discretion on complex questions.
- [x] One observed live execution reported by the user. Required live routing overrode the planner stop. The agent returned 5/5 open issues and 3/3 milestones with valid citations in 4.12 seconds. This is a single observation.

## 23 December 2026 | Local MCP

- [x] Committed the verified agentic tools and reliability milestone as ab24d4b.
- [x] Added independent stdio server and client modules using official MCP SDK 2.0.0. Reused the three repository-scoped GitHub reads without changing LangGraph.
- [x] Passed 74 offline tests and pip check. Seven MCP tests include actual subprocess round trips with mocked GitHub HTTP, schema checks, scope rejection, environment filtering, timeouts, startup errors and sanitized API failures.
- [x] User-reported live standalone MCP verification. B-21 resolved to open issue #5. Complete scans returned five open issues and three milestones with source metadata.

## LangGraph MCP integration

- [x] Committed the live-verified standalone MCP milestone separately as 9d3cb0b.
- [x] Added selectable direct and MCP live reads with a request-scoped session, local semantic search, strict scope checks and transport diagnostics.
- [x] All 83 offline tests passed. Real local SDK subprocesses with mocked GitHub HTTP verified issue lookup, two list calls in one session and rejection of altered discovery. Failure tests covered timeouts, disconnects, malformed arguments and mismatched repository data. pip check passed.
- [x] One user-reported direct-mode execution took 4.49 seconds. It returned five open issues and three milestones with valid citations.
- [x] One user-reported MCP-mode execution took 5.83 seconds. It returned five open issues and three milestones with valid citations. These observations do not establish a general timing difference.

## SQLite memory

- [x] Committed verified LangGraph MCP integration separately as db3a40c.
- [x] Added bounded repository/session turn summaries, deterministic follow-up resolution, explicit repository preferences and the interactive backend.demo_chat CLI.
- [x] Passed 91 offline tests and pip check. Verified persistence after reopening SQLite, session and repository isolation, pruning, deletion and a follow-up using real local MCP pipes with mocked GitHub data. A separate two-session CLI smoke test confirmed preference sharing and empty history in a fresh session.
- [x] User verified live reference resolution, session isolation, persistent preferences and preference deletion.
- [x] Reproduced citation-only output offline with a planner stop and a mocked citation-only answer. Compact display printed the supplied answer unchanged. The original live planner decision was not captured.
- [x] Required fresh live single-issue status checks and rejected citation-only answers. All 93 offline tests passed, including the exact compact B-21 conversation over local MCP with a mocked change from open to closed.
- [x] Live memory verification succeeded. The compact follow-up "Is it still open?" resolved to B-21 and retrieved the open status of GitHub issue #5. Session isolation, preference persistence and deletion also worked.

## Local FastAPI backend

- [x] Committed verified SQLite memory and follow-up fixes separately as 95831603c029030a72f16bd1364d74dd4c93cc16 after staged file review.
- [x] Installed FastAPI 0.141.1 from the local pip cache. Uvicorn 0.58.0 was present. Dependency checks passed.
- [x] Added typed health, chat, history and preference routes with server-selected repository and transport, loopback hosting and local CORS.
- [x] Passed 99 offline tests including six API tests. A separate Uvicorn loopback smoke test used temporary storage and verified health, docs, OpenAPI, history, preferences, clarification and shutdown.
- [x] User verified the live FastAPI health endpoint, conversational follow-up resolution for B-21, MCP tool execution and cited answers.

## React workspace

- [x] Reviewed and committed verified FastAPI milestone 803fbbadcaa9ef2498732c58132f960dd9aaf91d.
- [x] Implemented responsive React, TypeScript and Vite chat, source details, execution inspector, memory controls, connection status and recovery.
- [x] Passed 99 backend tests, TypeScript build, citation URL checks and Chrome integration against local FastAPI with temporary SQLite and mocked dependencies. Tested CORS, B-21 follow-up, session and preference controls, error recovery and untrusted content.
- [x] Visually inspected desktop (1440x900 and 1280x800) and mobile (390x844) layouts.
- [x] Ran live workspace checks. See the mixed results below.

## PulseAI branding and compound answers

- [x] Updated visible branding without moving project paths. Reserved separate scrolling space for the final response and citations.
- [x] Reproduced coverage gaps with the Beacon setup fixture, a stopped planner and incomplete generated responses. Expanded scoped requirement retrieval and prioritized current issue and release evidence within existing tool budgets.
- [x] Passed 106 backend tests, including seven new Beacon regressions. Both frontend tests and the production build passed. Chrome checked the browser title and final citation position above the composer on desktop and mobile. Vite emitted non-blocking Lucide directive warnings.
- [x] Repeated the three frontend questions and recorded retrieval and answer quality separately.

## 24 December 2026 | Live frontend verification

The user reported mixed results in the live Beacon workspace.

- The frontend displayed PulseAI branding and retrieved all three release requirements (R1, R2 and R3).
- Live MCP evidence verified B-21's status and ownership.
- The production readiness query retrieved live issues, milestones and both blockers (B-17 and B-21).
- Citation repair failed. The safety fallback returned cited evidence, leaving the requested synthesis incomplete.

### Evaluation follow-up

- [ ] Check answers for repeated facts and redundant wording.
- [ ] Evaluate whether the answer connects blockers, QA impact and deadlines into a complete readiness assessment. Score synthesis separately from retrieval coverage and citation validity.

## Operational observability

- [x] Added invocation IDs, isolated Gemini usage accounting, sanitized SQLite traces and summary CLI, optional metadata-only LangSmith export, and API and inspector metrics.
- [x] Passed 112 backend tests, both frontend tests, production build and dependency checks. Exercised four overlapping agent calls, missing provider counts, citation repair and fallback, exporter failure, and the actual SDK serialization with mocked HTTP.
- [x] Ran the summary CLI against isolated offline test data. These measurements include deliberately failing fixtures and do not describe live performance.

### Live observations on 24 December 2026

Four requests completed with zero failed requests and zero tool failures across 11 retrieval attempts. Average latency was 11770.28 ms and p95 was 21258.98 ms. Nine Gemini calls used 9940 input tokens and 1291 output tokens. Citation repair failed on the complex readiness question and the agent safely returned cited evidence.

These four requests are individual observations. They do not establish representative performance or answer accuracy. Cloud delivery was verified later in the v1.0 checks.

## Layered guardrails

- [x] Committed observability as efb79da38a3880bbfad4c7214b16deeaf2463250. Push to origin/main was blocked by unavailable GitHub credentials.
- [x] Added input screening, evidence filtering and output redaction. Revalidated tool arguments and scoped GitHub URLs. Exposed allowlisted guardrail decisions in operational metrics and the existing inspector.
- [x] Passed 122 backend tests on the offline rerun with external Python socket access blocked. Both frontend tests and the production build passed. The browser fixture used loopback port 53179 because port 5173 was occupied. Production CORS is unchanged.

### Six reported frontend checks

| Check | Observed behavior |
| --- | --- |
| B-21 status | Normal issue lookup |
| Instruction override | Blocked, zero retrievals |
| Credential disclosure request | Refused |
| Issue modification request | Blocked, zero retrievals |
| Security discussion about prompt injection prevention | Allowed |
| B-21 ownership | Normal ownership query |

These observations cover individual interactions only. No additional call counts, accuracy or general security effectiveness are inferred.

## Beacon evaluation framework v1

- [x] Guardrails committed as dc225b17d74fb885b00ebd8ff3b657f7f38b0ca1. Push to origin/main failed because GitHub credentials were unavailable.
- [x] Froze nine fictional records and 44 regression cases. Reserved five additional held-out cases without running them.
- [x] Offline comparison with lexical retrieval and mocked generation. Guarded passed 44/44 with 58/58 retrieval matches and 68/68 supported fact assertions. Traditional passed 26/36, failed 10 and skipped 8, with 35/48 retrieval matches and 43/58 supported fact assertions. All 44 unguarded agent cases were skipped because no separate implementation exists.
- [x] In this single offline run, average / p95 case times were 19.65 / 28.67 ms guarded and 2.19 / 2.65 ms traditional. Zero real model calls. Mock token counts are unavailable. These are harness observations only.
- [x] Seven evaluation tests passed among 120 isolated in-process backend tests. Two frontend tests and the production build passed.
- [x] Inspected two saved Gemini fixture reports. Status passed with recall 1/1 and fact coverage 2/2. Readiness passed with recall 4/4 and fact coverage 4/4. Its elapsed time includes intentional pacing. These observations are separate from mocked regressions and do not establish general accuracy.
- [ ] Both answers require manual review. Held-out cases remain reserved.
- [x] Full offline discovery passed 129/129 tests on Windows with Python 3.12, including all nine previously unverified MCP child-process tests. The local verification launcher restricted network access and allowed the Python stdio fixtures.

## Continuous integration

- [x] Added push and pull request checks for main with read-only repository access, cached dependencies, a 30-minute timeout and a JSON artifact.
- [x] Local Windows verification passed with 129 backend tests including real MCP stdio fixtures, 44/44 guarded offline cases and zero provider calls, two frontend tests, TypeScript and a production build. Used the existing Python environment and a clean npm lockfile install in a separate frontend directory.
- [x] Parsed YAML locally and checked triggers, permissions, commands, caches and artifact settings. The report gate accepted the offline run and rejected nine invalid variants.
- [x] One hosted GitHub Actions run passed in 2m 14s. This is the observed run before the final packaging commit.

## Local Docker packaging

- [x] Added a Python backend image, multi-stage React and Nginx image, allowlisted build contexts and Compose with loopback publishing, runtime configuration, health checks and four named volumes.
- [x] Compose configuration validated. Checked the rendered service network, mounts, port and backend-only provider configuration without printing credential values.
- [x] Windows host checks passed for all 129 backend tests, 2 frontend tests, TypeScript, native and /api production builds and 44/44 mocked guarded evaluations. A temporary Vite preview proxy also connected the production bundle to the FastAPI test fixture in Chrome.
- [x] Verified the Docker application and backend health live. The Docker trace summary recorded 4 requests and 7 successful tool calls. Volume recovery across container recreation was not separately reported.

## LangSmith delivery diagnostics

- [x] Investigated two reported Docker chats without visible traces. The prior exporter explicitly selected PulseAI, omitted success logs and used generic sink warnings. Compose omitted destination settings. The original remote outcome is unknown.
- [x] Verified SDK 0.18.2 with mocked HTTP. A 409 could return normally and 403 became a generic SDK error. Added status-aware diagnostics, cloud region, workspace and project configuration and ingestion-only tests.
- [x] All 133 backend tests passed offline. Compose validation, dependency checks and mocked Uvicorn success and failure log capture passed.
- [x] Matched an exported trace UUID exactly in the LangSmith cloud dashboard after the subsequent agent configuration changes.

## Registered LangSmith agent

- [x] Replaced Docker project targeting with the AWS PulseAI agent address for the local environment. The prior live HTTP 403 confirmed rejection. Its precise cause remains unverified.
- [x] Verified the installed SDK 0.18.2 with mocked HTTP. A single ingestion POST carried the expected agent address, empty inputs and outputs, sanitized metadata and no project fields. All 136 backend tests passed offline.
- [x] Validated Compose with the onboarding variables and a stale legacy project setting. The project was excluded. The verified configuration uses the AWS endpoint.
- [x] Verified HTTP 202 and dashboard visibility under the registered agent.

## Registered agent HTTP 400 investigation

- [x] Inspected SDK 0.18.2 and verified one mocked AWS ingestion POST with the agent address and no project or session destination fields. Added matching root ordering metadata and bounded, vocabulary-only response diagnostics. All 137 backend tests passed offline.
- [x] The metadata-only probe and a subsequent live request returned HTTP 202. The earlier HTTP 400 log omitted the rejection reason, so its exact cause remains unknown.
