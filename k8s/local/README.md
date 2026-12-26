# PulseAI on kind | Phases 2.3 through 2.5

Files 00 through 04 define the nine infrastructure resources. Phase 2.3 was verified live with an active namespace, two application ConfigMaps, two ClusterIP Services, four Pending claims and no application Pods. Phase 2.4 adds a separate credential helper and a one-time synchronization Job. Run them only when authorized. Never apply this entire directory at once. The existing images are `pulseai-backend:v1.0` and `pulseai-frontend:v1.0`.

**Reusable demo.** After the temporary AWS deployment was decommissioned, both local application Pods were Ready and all four original PVCs remained Bound. The kind deployment uses its own images and storage. Go directly to [local access](#4-open-the-workspace-privately). Do not rerun bootstrap or recreate the Secret. For a fresh cluster, start with [image loading](../../README.md#local-kubernetes-with-kind), then follow the numbered phases below.

## Verified behavior and recovery checks

Bootstrap verified nine sources and nine chunks in 37 seconds. Live retrieval returned five open issues and three milestones. B-21 and follow-up resolution worked. After intentional backend Pod deletion the replacement was observed Ready at about 15 seconds of Pod age. The frontend recovered from temporary unavailability. The single backend had brief downtime of unmeasured duration. Memory survived and semantic search worked after replacement.

For a recovery check, compare the volume names against your earlier output and inspect readiness before retrying a chat.

```powershell
kubectl --context kind-pulseai -n pulseai get pods
kubectl --context kind-pulseai -n pulseai get pvc -o 'custom-columns=CLAIM:.metadata.name,STATUS:.status.phase,VOLUME:.spec.volumeName'
kubectl --context kind-pulseai -n pulseai get endpointslices
```

All four volume names stayed unchanged in the observed run. If history appears missing, check the session and repository scope first. If the frontend stays unready, check backend readiness and Service endpoints before restarting Nginx. A broad semantic query returned insufficient evidence despite a later successful targeted search. Check indexed scope and try a specific issue reference before diagnosing storage failure.

Local claims are vulnerable to cluster deletion. There is no public authentication layer. The [decommissioned EKS demo](../eks/README.md) is documented separately. The [measurements](../../PROGRESS.md#local-kubernetes-verification) are limited samples without load testing.

## Files and order

| Order | File | Purpose |
| --- | --- | --- |
| 1 | [00-namespace.yaml](00-namespace.yaml) | Create the cluster-scoped Namespace named `pulseai`. |
| 2 | [01-configmap.yaml](01-configmap.yaml) | Supply non-sensitive backend configuration for the Beacon repository, MCP, storage and optional tracing. |
| 3 | [02-nginx-configmap.yaml](02-nginx-configmap.yaml) | Supply the frontend proxy configuration for Kubernetes DNS. |
| 4 | [03-persistent-volume-claims.yaml](03-persistent-volume-claims.yaml) | Request four independent volumes from the local `standard` StorageClass. |
| 5 | [04-services.yaml](04-services.yaml) | Create internal backend and frontend ClusterIP Services before starting Nginx. |
| 6 | [create-secret.ps1](create-secret.ps1) | Create the backend Secret interactively. Public bootstrap can also run without this Secret. |
| 7 | [05-bootstrap-job.yaml](05-bootstrap-job.yaml) | Populate the model cache and repository index before any API Pod starts. |
| 8 | [06-backend-deployment.yaml](06-backend-deployment.yaml) | Start one FastAPI Pod after bootstrap completes. |
| 9 | [07-frontend-deployment.yaml](07-frontend-deployment.yaml) | Start Nginx after the backend rollout succeeds. |

## Workload configuration

Use `pulseai-config` as the backend environment. The repository is `Yash-R09/Beacon-Workspace` and the transport is `mcp`. The existing backend starts its MCP child over stdio. No MCP network Service is needed.

The bootstrap Job does not use Gemini. Before starting the backend, check that `GEMINI_MODEL` in the live ConfigMap matches the model available to your account. The Job reads only the repository scope and `HF_HOME` from this ConfigMap.

LangSmith defaults to disabled. The optional exporter uses the AWS regional endpoint, agent `pulseai` and environment `local`. Set the workspace UUID only when needed. Leave legacy project settings and automatic tracing unset.

## Phase 2.4 credential setup

From an interactive PowerShell 7+ terminal at the repository root, run the helper only when ready to create `pulseai-secrets`. Do not dot-source it.

```powershell
.\k8s\local\create-secret.ps1
```

The helper checks that the namespace is Active on `kind-pulseai`. Enter the required `GEMINI_API_KEY` for future chat requests. Enter a read-only `GITHUB_TOKEN` for private access or press Enter to omit it for public reads. Both prompts are masked. LangSmith remains disabled.

The helper pipes an in-memory JSON manifest to a create-only kubectl process over stdin. No credential file, command-line value or Secret manifest is needed. Creation fails if the Secret exists. Do not delete it just to retry bootstrap. If creation fails, check connectivity, permissions and whether the name already exists. Use this metadata check to verify the name.

```powershell
kubectl --context kind-pulseai -n pulseai get secret pulseai-secrets -o name
```

The helper disposes secure inputs and clears temporary references. Plaintext exists briefly in process memory during serialization. Restrict cluster access and avoid shell tracing or dumping Secrets. The Job receives only the optional GitHub key. Nginx and Vite need no provider credentials.

## Service and proxy contract

Deployment selectors and Pod template labels include both values in the corresponding row.

| Service | app.kubernetes.io/name | app.kubernetes.io/component | TCP port and targetPort |
| --- | --- | --- | --- |
| backend | pulseai | backend | 8000 |
| frontend | pulseai | frontend | 80 |

The bootstrap Pod uses component `bootstrap` so neither Service selects it.

Mount the `default.conf` key from `pulseai-nginx` read-only at `/etc/nginx/conf.d/default.conf` in the frontend using subPath. Restart the frontend after a config change or backend Service recreation. Nginx resolves `backend:8000` at startup through the Pod's DNS configuration. The Service must exist first. The Docker configuration remains separate.

The frontend image already uses `/api`. Nginx strips that prefix, passes the original loopback host, keeps the 240-second read timeout and rejects unknown hosts. HTTP probes set the Host header to `localhost` on both containers. Use localhost port-forwarding for browser access. No NodePort, LoadBalancer or Ingress is needed.

## Storage and binding

| Claim | Size | Planned container directory |
| --- | --- | --- |
| pulseai-chroma-pvc | 2Gi | `/app/backend/data/chroma` |
| pulseai-memory-pvc | 1Gi | `/app/backend/data/memory` |
| pulseai-traces-pvc | 1Gi | `/app/backend/data/traces` |
| pulseai-models-pvc | 2Gi | `/home/pulse/.cache/huggingface` |

Each claim requests ReadWriteOnce. If `standard` uses `WaitForFirstConsumer`, Kubernetes delays provisioning and binding until it can schedule a Pod that uses the claim. All four may show Pending at this stage. Later, the bootstrap Job can bind Chroma and models first, while memory and traces wait for the backend. Investigate scheduling and PVC events if a claim stays Pending with a consumer.

ReadWriteOnce permits multiple Pods on the same node. Use one backend replica with Recreate and run standalone sync only while the API is stopped. Check write permissions for backend UID 10001 on the mounted directories. A new claim starts without existing Docker data. Treat kind storage as disposable when deleting the cluster.

## Phase 2.3 infrastructure commands for a fresh cluster

Skip this section on the verified cluster. For a fresh cluster, run from the repository root in PowerShell only when live application is authorized. All commands explicitly target `kind-pulseai`. Check the node and binding mode before applying.

```powershell
kubectl --context kind-pulseai get nodes
kubectl --context kind-pulseai get storageclass standard -o "custom-columns=NAME:.metadata.name,BINDING:.volumeBindingMode"
kubectl --context kind-pulseai apply -f k8s/local/00-namespace.yaml
kubectl --context kind-pulseai -n pulseai apply -f k8s/local/01-configmap.yaml
kubectl --context kind-pulseai -n pulseai apply -f k8s/local/02-nginx-configmap.yaml
kubectl --context kind-pulseai -n pulseai apply -f k8s/local/03-persistent-volume-claims.yaml
kubectl --context kind-pulseai -n pulseai apply -f k8s/local/04-services.yaml
```

These read-only checks verify the live resources after application.

```powershell
kubectl --context kind-pulseai get namespace pulseai
kubectl --context kind-pulseai -n pulseai get configmap pulseai-config pulseai-nginx
kubectl --context kind-pulseai -n pulseai get pvc
kubectl --context kind-pulseai -n pulseai describe pvc pulseai-chroma-pvc
kubectl --context kind-pulseai -n pulseai get service backend frontend -o wide
kubectl --context kind-pulseai -n pulseai get endpointslices
kubectl --context kind-pulseai -n pulseai get pods
```

Expect two named ConfigMaps, four PVCs and two ClusterIP Services. Kubernetes may also create its own ConfigMaps. No application Pods or ready Service endpoints are expected yet. Offline syntax and consistency checks cannot establish live admission, storage provisioning, DNS resolution or application health.

## Phase 2.4 bootstrap

**Keep the backend stopped while synchronizing.** ReadWriteOnce allows more than one Pod on the same node. Do not run sync alongside FastAPI, another Job or a CLI process using the same embedded Chroma directory. Check for existing consumers before every run.

```powershell
kubectl --context kind-pulseai -n pulseai get deployments,jobs,pods
kubectl --context kind-pulseai -n pulseai describe pvc pulseai-chroma-pvc
```

On the initial run there should be no backend or bootstrap Pods. If a future backend Deployment exists, scale it to zero, wait for its Pods to terminate and check the PVC's Used By field again. Stop if any process still has the index open.

```powershell
# Only for a later resync with an existing backend Deployment named backend
kubectl --context kind-pulseai -n pulseai scale deployment/backend --replicas=0
kubectl --context kind-pulseai -n pulseai wait --for=delete pod -l app.kubernetes.io/component=backend --timeout=3m
```

The Job uses the preloaded backend image. The first run requires outbound access to Hugging Face and GitHub. It checks both mounts for write access and verifies a 384-dimensional MiniLM embedding. It calls the same `sync_repository` function as `python -m backend.ingestion.sync`, with the CLI defaults of three pages of 100 per record type. The Python entry point lets the Job check complete scans explicitly. It closes and reopens Chroma, compares the scoped source count with inserted, updated and skipped records, then requires a scoped search hit. An empty repository or incomplete scan fails bootstrap. Partial updates can already be on disk, so resolve the cause and rerun before serving.

FastAPI uses `github_minilm_v1`. The standalone Markdown demo initializes `beacon_minilm_v1` separately via `backend.demo_vector_store`. That collection is unnecessary for the workspace and is left untouched.

### Apply and check completion

Run only after the exclusive-access check. Server dry-run validates admission without launching a Pod. The following apply starts real synchronization.

```powershell
kubectl --context kind-pulseai -n pulseai apply --dry-run=server -f k8s/local/05-bootstrap-job.yaml
if ($LASTEXITCODE -ne 0) { throw 'Job validation failed' }
kubectl --context kind-pulseai -n pulseai apply -f k8s/local/05-bootstrap-job.yaml
if ($LASTEXITCODE -ne 0) { throw 'Job submission failed' }
kubectl --context kind-pulseai -n pulseai get job pulseai-bootstrap
kubectl --context kind-pulseai -n pulseai get pods -l job-name=pulseai-bootstrap
kubectl --context kind-pulseai -n pulseai get pvc
kubectl --context kind-pulseai -n pulseai logs -f job/pulseai-bootstrap --pod-running-timeout=3m
kubectl --context kind-pulseai -n pulseai wait --for=condition=complete job/pulseai-bootstrap --timeout=21m
if ($LASTEXITCODE -ne 0) { throw 'Bootstrap incomplete. Inspect the Job and Pods before continuing.' }
kubectl --context kind-pulseai -n pulseai get job pulseai-bootstrap
kubectl --context kind-pulseai -n pulseai get pvc
```

Expect 1/1 completions, a MiniLM dimension check, complete scan counters and positive verified source and chunk counts. Model and Chroma claims should become Bound. Memory and trace claims can remain Pending under WaitForFirstConsumer until a backend Pod mounts them. No Deployment is part of this phase.

### Troubleshooting and retry

The deadline is 20 minutes across attempts. The controller permits one retry with a new Pod. A failed Job can leave a completion wait running until timeout. Inspect events and logs in a second terminal.

```powershell
kubectl --context kind-pulseai -n pulseai describe job pulseai-bootstrap
kubectl --context kind-pulseai -n pulseai describe pods -l job-name=pulseai-bootstrap
kubectl --context kind-pulseai -n pulseai logs -l job-name=pulseai-bootstrap --prefix --tail=100
kubectl --context kind-pulseai -n pulseai describe pvc pulseai-models-pvc
kubectl --context kind-pulseai -n pulseai describe pvc pulseai-chroma-pvc
```

- **Pending or mount failure**. Check the StorageClass, node capacity and provisioner events. Requests are 500m CPU and 1Gi RAM. Limits are two CPUs and 3Gi RAM.
- **Storage permissions**. Verify both mount paths, the ConfigMap cache path and read/write access for UID and GID 10001. The Job sets fsGroup 10001. Verify that the local provisioner honors it. If necessary have the operator correct ownership or group write permissions only on the affected volume directories. Keep the process non-root and avoid world-writable permissions.
- **Initialization or scan failure**. Check model download connectivity, GitHub access, pagination and rate limits. Wait for a rate limit to reset before retrying. Inspect all attempts without sharing sensitive logs.

For a manual retry, first confirm the Job is terminal, preserve any diagnostics, resolve the cause and verify the backend is still stopped. Applying an unchanged completed Job will not run it again. Remove only the terminal Job and wait for cleanup.

```powershell
kubectl --context kind-pulseai -n pulseai delete job pulseai-bootstrap --cascade=foreground --wait=true
if ($LASTEXITCODE -ne 0) { throw 'Stop and inspect Job cleanup' }
kubectl --context kind-pulseai -n pulseai get pods
kubectl --context kind-pulseai -n pulseai describe pvc pulseai-chroma-pvc
```

Keep the PVCs and Secret. Once there are no remaining consumers, repeat the apply and completion checks above. Resume the backend only after successful verification.

## Phase 2.5 local deployments

**Recorded live prerequisite.** The Phase 2.4 Job completed in 37 seconds. MiniLM returned 384 dimensions. Complete scans of issues, pull requests and milestones produced six issues and three milestones, with nine sources and nine chunks verified. Chroma and model cache claims were Bound. Memory and trace claims were Pending without consumers. These observations cover bootstrap only.

Run these PowerShell commands from the repository root for a fresh rollout. Do not apply the entire folder. Kubernetes does not enforce Job ordering across these Deployments.

### 1. Check prerequisites and validate both manifests

Require a completed bootstrap, no ongoing synchronization and the same working Gemini model ID as the existing configuration. Only query the non-sensitive field. A model ID in a ConfigMap cannot establish provider availability. Confirm the Secret was provisioned separately with the required Gemini key. The optional GitHub key is for authorized reads. LangSmith remains disabled and its key is not mounted.

```powershell
kubectl --context kind-pulseai -n pulseai wait --for=condition=complete job/pulseai-bootstrap --timeout=30s
if ($LASTEXITCODE -ne 0) { throw 'Stop. Verify the completed bootstrap Job.' }
kubectl --context kind-pulseai -n pulseai get jobs,pods,pvc,svc
if ($LASTEXITCODE -ne 0) { throw 'Check access to the namespace.' }
$model = kubectl --context kind-pulseai -n pulseai get configmap pulseai-config -o 'jsonpath={.data.GEMINI_MODEL}'
if ($LASTEXITCODE -ne 0 -or $model -cne 'gemini-3.5-flash-lite') { throw 'Check the live model ID against the verified configuration.' }
Write-Output "Configured Gemini model is $model"
foreach ($file in '06-backend-deployment.yaml', '07-frontend-deployment.yaml') {
    kubectl --context kind-pulseai -n pulseai apply --dry-run=server -f "k8s/local/$file"
    if ($LASTEXITCODE -ne 0) { throw "Admission failed for $file" }
}
```

Check the output for the two ClusterIP Services, both Bound bootstrap claims and no active Job or other Chroma writer. The server dry-run tests admission only. It does not start the images or check that keys exist.

### 2. Roll out the backend first

The image starts its own Uvicorn command. One replica with Recreate avoids overlapping backend versions during updates. The 270-second termination grace period allows time for the 240-second chat path, MCP cleanup and Chroma shutdown. Allow downtime and avoid new chats during maintenance.

```powershell
kubectl --context kind-pulseai -n pulseai apply -f k8s/local/06-backend-deployment.yaml
if ($LASTEXITCODE -ne 0) { throw 'Backend submission failed' }
kubectl --context kind-pulseai -n pulseai rollout status deployment/backend --timeout=10m
if ($LASTEXITCODE -ne 0) { throw 'Stop before starting the frontend' }
kubectl --context kind-pulseai -n pulseai get pvc
kubectl --context kind-pulseai -n pulseai get endpointslices -l kubernetes.io/service-name=backend
```

Expect all four PVCs to be Bound now, including memory and traces. A bound claim does not prove SQLite can write to its directory.

### 3. Roll out the frontend and inspect both services

The frontend inherits the Nginx image entrypoint and user settings for port 80. RollingUpdate allows one extra frontend Pod without dropping the current ready replica. Only the default server configuration is mounted. React assets remain in the image.

```powershell
kubectl --context kind-pulseai -n pulseai apply -f k8s/local/07-frontend-deployment.yaml
if ($LASTEXITCODE -ne 0) { throw 'Frontend submission failed' }
kubectl --context kind-pulseai -n pulseai rollout status deployment/frontend --timeout=5m
if ($LASTEXITCODE -ne 0) { throw 'Check frontend events and backend readiness' }
kubectl --context kind-pulseai -n pulseai get deployments,pods,services,pvc -o wide
kubectl --context kind-pulseai -n pulseai get endpointslices
kubectl --context kind-pulseai -n pulseai logs deployment/backend --tail=60
kubectl --context kind-pulseai -n pulseai logs deployment/frontend --tail=60
```

### 4. Open the workspace privately

Keep this terminal open. If Docker Compose already owns 8080, choose another local port such as 8081 and adjust the URLs below.

```powershell
kubectl --context kind-pulseai -n pulseai port-forward --address 127.0.0.1 service/frontend 8080:80
```

In another terminal, test the frontend and the proxied API.

```powershell
(Invoke-WebRequest http://127.0.0.1:8080/).StatusCode
Invoke-RestMethod http://127.0.0.1:8080/api/health
```

Open [PulseAI](http://127.0.0.1:8080). Expect HTTP 200 and health status ok, the Beacon repository and mcp mode. Stop forwarding with Ctrl+C. Restart the forward if the selected Pod changes.

All probes use the localhost Host header. Backend startup, liveness and readiness call /health. Frontend startup and liveness use / so a backend outage does not restart Nginx. Frontend readiness checks /api/health through the backend Service.

Health establishes that FastAPI initialized, including opening Chroma. It does not test a populated index, model loading, Gemini access, GitHub availability, MCP calls or SQLite writes. For functional verification ask about B-21, check a live citation and MCP transport, then ask a follow-up in the same session. Inspect history, preferences and trace persistence. Live questions may consume provider quota.

### Cache-only model check

Bootstrap populated the shared Hugging Face cache. A fresh process still needs to prove that the image can resolve the exact model and encode from that cache. Neither Deployment sets HF_HUB_OFFLINE. During a later quiet maintenance window, this optional check starts a separate Python process in the backend. It may temporarily increase memory consumption. The flag applies only to that process.

```powershell
kubectl --context kind-pulseai -n pulseai exec deployment/backend -- env HF_HUB_OFFLINE=1 python -c "from backend.rag.embeddings import embed_texts; print(embed_texts(['Beacon']).shape)"
```

Only consider enabling cache-only mode for the backend after confirming (1, 384) with the intended image and PVC. Keep bootstrap able to download missing weights. If loading fails, verify HF_HOME, cache contents and permissions before changing settings. This flag would not make GitHub or Gemini calls offline.

### Troubleshooting and safe updates

```powershell
kubectl --context kind-pulseai -n pulseai describe pods -l app.kubernetes.io/component=backend
kubectl --context kind-pulseai -n pulseai describe pods -l app.kubernetes.io/component=frontend
kubectl --context kind-pulseai -n pulseai get events --sort-by=.metadata.creationTimestamp
kubectl --context kind-pulseai -n pulseai describe pvc pulseai-memory-pvc
kubectl --context kind-pulseai -n pulseai describe pvc pulseai-traces-pvc
```

- For FailedMount or SQLite write failures, check the four paths above, available space, provisioning events and directory write access for UID and GID 10001. Verify fsGroup support on the provisioner. Stop all consumers before repairing volume ownership. Do not delete claims, switch to root or grant universal write access.
- For CreateContainerConfigError, verify the referenced ConfigMap, Secret and required key names with the operator. Avoid printing Secret contents. For frontend readiness failures, check backend endpoints and Nginx logs first.
- For backend updates, pause traffic, check that no sync is running and take a consistent backup before any data-format change. Use a distinct image tag already loaded into kind. Reusing a tag with IfNotPresent can retain an older image. Review the server dry-run and repeat the backend apply and rollout checks. Keep one replica and Recreate. Never force-delete a terminating backend or start another writer while shutdown is in progress.
- For environment-only changes, restart the backend after updating its configuration. A subPath ConfigMap change requires a frontend restart. Use the appropriate command below only when needed and wait for each rollout separately.

```powershell
kubectl --context kind-pulseai -n pulseai rollout restart deployment/backend
kubectl --context kind-pulseai -n pulseai rollout status deployment/backend --timeout=10m
kubectl --context kind-pulseai -n pulseai rollout restart deployment/frontend
kubectl --context kind-pulseai -n pulseai rollout status deployment/frontend --timeout=5m
```

For rollback, inspect history first. Confirm the previous image is available, the previous revision used one writer and the stored data is compatible. An initial rollout has no previous revision. Undo restores a Pod template only. Restore compatible ConfigMaps or Secrets separately when necessary. PVC contents are not reverted.

```powershell
kubectl --context kind-pulseai -n pulseai rollout history deployment/backend
# Only after confirming the previous revision is safe
kubectl --context kind-pulseai -n pulseai rollout undo deployment/backend
if ($LASTEXITCODE -ne 0) { throw 'Rollback failed. Inspect revision history.' }
kubectl --context kind-pulseai -n pulseai rollout status deployment/backend --timeout=10m
```

Recheck the endpoints, health and a cited question after recovery. For an image rollback of the frontend, use the same history, undo and status commands with deployment/frontend. Reconcile the local manifests with the working configuration before the next apply.
