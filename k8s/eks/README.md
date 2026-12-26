# PulseAI on Amazon EKS | Infrastructure and workloads

**Verified and decommissioned.** The Sydney cluster was temporary. Use the [preserved kind environment](../local/README.md#4-open-the-workspace-privately) for demonstrations. Both local application Pods were Ready and all four original PVCs were Bound after AWS cleanup.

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

## Release and teardown record

After the [private ECR publication](phase6/README.md#verified-delivery), the server-side preview and operator-approved backend and frontend rollouts passed. The guarded rollback restored the original `v1.0` digests. All four EBS volume identities remained unchanged until intentional teardown.

The operator deleted the workloads, four application EBS volumes, EKS control plane, EC2 worker, root disk and dedicated VPC. No active PulseAI CloudFormation stacks remained. No cluster-specific CloudWatch log groups were found. Both ECR repositories and their images were deleted. The GitHub publishing variables, publisher role and inline policy were removed. The operator verified deletion of the GitHub OIDC provider in AWS. Exact downtime and final AWS charges were not measured.

## Before recreating the demo

The remaining instructions apply to a **future approved deployment**. Do not use the historical image pins or the previous recovery record as deployment inputs.

1. Recheck regional support, quotas, budget and permissions. Review [cluster.yaml.example](cluster.yaml.example) in a private copy with an approved operator CIDR. Recreate the VPC, cluster, managed worker, add-ons and storage permissions after validation. Keep the public API restricted.
2. Recreate private `pulseai-backend` and `pulseai-frontend` repositories with immutable tags. Check the existing OIDC provider state, re-establish federation and the restricted role, then restore both [GitHub publishing variables](phase6/README.md#2-separate-administrator-approval).
3. Republish the approved commit and verify **both new registry digests**. Refresh the image pins in a reviewed deployment copy before rendering. Use the same backend digest in the [Job](05-bootstrap-job.yaml.template) and [backend](06-backend-deployment.yaml.template) and the frontend digest in the [frontend](07-frontend-deployment.yaml.template). The [renderer](render.ps1) substitutes only the registry owner. It cannot discover or update digests.
4. Follow the [fresh deployment sequence](#fresh-deployment-after-separate-provisioning-approval) for new claims, runtime credentials and initial bootstrap. The Phase 6 rollout helper requires an existing healthy deployment and pullable previous images.

## Architecture and exposure

- The `pulseai-eks` template uses EKS 1.37 with `STANDARD` support in Sydney. Auto Mode is off. Standard support avoids extended support fees and allows automatic upgrades at the end of standard support. Recheck the [version calendar](https://docs.aws.amazon.com/eks/latest/userguide/kubernetes-versions.html) before use.
- Let eksctl create a dedicated VPC across `ap-southeast-2a` and `ap-southeast-2b`. The managed node group `pulseai-workers` stays in zone a. One On-Demand Linux x86_64 `t3.medium` runs Amazon Linux 2023 with a 30 GiB encrypted gp3 root disk. Minimum, desired and maximum are one. There is no failover worker. Instance offerings do not guarantee capacity.
- NAT gateways are disabled. Use the generated public subnet with public IPv4 auto-assignment and an Internet Gateway route. Verify DNS and outbound HTTPS to EKS, EKS Auth, EC2, ECR, S3, GitHub, Hugging Face and Gemini. Pods use VPC CNI outbound translation through the node. An SCP prohibiting public addresses or Internet Gateways blocks this design. Stop for review if so.
- Nodes use the private Kubernetes API endpoint. The public API endpoint accepts only the approved operator egress IPv4 /32 and still requires IAM authentication and Kubernetes authorization. A changing source address can lock out the operator. Keep SSH off, verify no public inbound security group rules and avoid opening application ports. Require IMDSv2 and block ordinary Pod access to instance metadata. Host-network Pods need separate scrutiny.
- Keep the application behind ClusterIP Services and a loopback-only kubectl port-forward to the frontend. No Ingress, NodePort, public load balancer or public authentication layer. The API endpoint allowlist does not secure an exposed application.

## Compatibility and IAM gates

The template uses the [eksctl 0.234.0 v1alpha5 fields](https://pkg.go.dev/github.com/weaveworks/eksctl@v0.234.0/pkg/apis/eksctl.io/v1alpha5). Field checks cannot establish regional support. AWS publishes 1.37 builds for [VPC CNI](https://docs.aws.amazon.com/eks/latest/userguide/managing-vpc-cni.html), [CoreDNS](https://docs.aws.amazon.com/eks/latest/userguide/managing-coredns.html) and [kube-proxy](https://docs.aws.amazon.com/eks/latest/userguide/managing-kube-proxy.html). Leave add-on versions unset for compatible defaults. Require regional confirmation for **all five** before provisioning.

| Managed add-on | Purpose and identity |
| --- | --- |
| eks-pod-identity-agent | Linux node agent for service account credentials. Verify agent health before relying on the associations. |
| vpc-cni | IPv4 Pod networking. Dedicated `kube-system/aws-node` association with `AmazonEKS_CNI_Policy`. |
| coredns | Cluster DNS. Check scheduling on the single worker. |
| kube-proxy | Service routing on the worker. |
| aws-ebs-csi-driver | Bind `AmazonEBSCSIDriverPolicyV2` only to `kube-system/ebs-csi-controller-sa`. Its tag conditions limit volume operations but do not guarantee isolation between clusters. |

Use separate [Pod Identity associations](https://docs.aws.amazon.com/eks/latest/eksctl/pod-identity-associations.html) with roles trusting `pods.eks.amazonaws.com` for `sts:AssumeRole` and `sts:TagSession`. Review the [EBS policy](https://docs.aws.amazon.com/aws-managed-policy/latest/reference/AmazonEBSCSIDriverPolicyV2.html). Verify support for the chosen driver version and dynamic provisioning tags. Do not grant storage IAM permissions to the worker or PulseAI. No application AWS role is planned.

**Permissions to recheck for future provisioning.** Ask the administrator to check effective SCPs, permissions boundaries, quotas and the following create, describe, tag, update and delete permissions for the intended resources. Sydney is the sole candidate. Stop on denial. Do not change SCPs or switch regions to evade restrictions.

- Operator and CloudFormation need EKS cluster, access entries, managed node groups, add-ons and Pod Identity associations, CloudFormation stacks, EC2 networking, public IP assignment, security groups, launch templates, Auto Scaling and encrypted EBS. Check service-linked role creation where needed, IAM role/policy attachment and restricted `iam:PassRole`. Check any account-required KMS grants.
- Check the EKS cluster role (`AmazonEKSClusterPolicy` or equivalent), node role (`AmazonEKSWorkerNodePolicy` including `eks-auth:AssumeRoleForPodIdentity` and `AmazonEC2ContainerRegistryPullOnly` or equivalent), and separate CNI and CSI roles. Confirm the node role does not inherit unnecessary add-on policies. Authorize scoped Kubernetes access for the operator including `pods/portforward`.
- Later, only an approved publisher needs ECR authentication and repository push permissions. Repository creation and deletion are separate privileges.

## Infrastructure preparation and guarded checks

Skip to [workload preparation](#workload-preparation) for the offline renderer. The cluster dry-run below is for repeat checks only.

Run from the repository root in PowerShell 7. Keep the operator address out of Git. Use only a public IPv4 egress address explicitly approved by the organization. Confirm the address independently, including VPN routing. The syntax check below cannot verify approval. Do not share the rendered config or dry-run output.

```powershell
$ErrorActionPreference = 'Stop'
$version = eksctl version
if ($LASTEXITCODE -ne 0 -or $version.Trim() -ne '0.234.0') { throw 'Review eksctl version first' }
$dir = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))
$config = Join-Path $dir.FullName 'cluster.yaml'
$ip = Read-Host 'Approved public IPv4 address only, without prefix'
$parsed = [ipaddress]::Parse($ip)
if ($parsed.AddressFamily -ne 'InterNetwork' -or $parsed.ToString() -ne $ip -or $parsed.GetAddressBytes()[0] -eq 0 -or [ipaddress]::IsLoopback($parsed)) { throw 'Check operator IPv4' }
$template = Get-Content k8s/eks/cluster.yaml.example -Raw
if (($template.Split('<APPROVED_OPERATOR_IPV4>/32')).Count -ne 2) { throw 'Unexpected CIDR template' }
$template.Replace('<APPROVED_OPERATOR_IPV4>', $ip) | Set-Content $config -Encoding utf8
```

Check the installed JSON schema offline with a Python environment containing PyYAML and jsonschema. Stop on any validation error. The private file remains outside Git.

```powershell
$schema = eksctl utils schema
if ($LASTEXITCODE -ne 0 -or !$schema) { throw 'Cannot obtain local schema' }
$schema | python -c "import json,sys,yaml,jsonschema; jsonschema.validate(yaml.safe_load(open(sys.argv[1], encoding='utf-8-sig')),json.load(sys.stdin))" $config
if ($LASTEXITCODE -ne 0) { throw 'Schema validation failed' }
```

### Later authorized read-only preflight

Only after separate AWS read permission, verify the approved account and region. Check for standard support, compatible default Linux amd64 builds and Pod Identity metadata for both service accounts. Stop on empty output, denied calls, unsupported platform versions or missing associations. Do not silently downgrade Kubernetes.

```powershell
$region = 'ap-southeast-2'
aws eks describe-cluster-versions --region $region --cluster-versions 1.37 --query 'clusterVersions[].{Version:clusterVersion,Status:versionStatus,End:endOfStandardSupportDate}'
if ($LASTEXITCODE -ne 0) { throw 'Version lookup failed' }
foreach ($name in 'eks-pod-identity-agent','vpc-cni','coredns','kube-proxy','aws-ebs-csi-driver') {
    $raw = aws eks describe-addon-versions --region $region --addon-name $name --kubernetes-version 1.37 --output json
    if ($LASTEXITCODE -ne 0) { throw "Lookup failed for $name" }
    $builds = @((ConvertFrom-Json -InputObject ($raw -join "`n")).addons.addonVersions | Where-Object {
        $_.architecture -contains 'amd64' -and ($_.compatibilities | Where-Object { $_.clusterVersion -eq '1.37' -and $_.defaultVersion })
    })
    if (!$builds.Count) { throw "No matching default for $name" }
    $builds | Select-Object addonVersion,architecture,compatibilities
    if ($name -in 'vpc-cni','aws-ebs-csi-driver') {
        foreach ($build in $builds) {
            aws eks describe-addon-configuration --region $region --addon-name $name --addon-version $build.addonVersion --query podIdentityConfiguration
            if ($LASTEXITCODE -ne 0) { throw "Identity check failed for $name" }
        }
    }
}
```

### Dry-run only

Keep the same PowerShell session. Treat eksctl as potentially making AWS discovery calls. Proceed only with authorized read access. The guard checks a single approved /32 and the unchanged reviewed template. Never remove `--dry-run` in this procedure.

```powershell
if ((Get-Content $config -Raw).Trim() -cne $template.Replace('<APPROVED_OPERATOR_IPV4>', $ip).Trim()) { throw 'Private config changed' }
if ((Read-Host 'Confirm approved /32 and read access by typing PREVIEW') -cne 'PREVIEW') { throw 'Stopped' }
eksctl create cluster --dry-run --config-file $config
if ($LASTEXITCODE -ne 0) { throw 'Stop and review configuration' }
```

Review the rendered region, version, support policy, endpoint allowlist, subnet placement, NAT settings, identities and worker count. Dry-run does not prove IAM access, capacity, add-on health or price. Remove only the private preview file and its empty temporary directory when done.

## Budget and stop conditions

These historical estimates reflect a USD 15-20 planning target over 48-72 hours. The configured USD 20 monthly budget was an alert threshold. Recheck credits, rates, taxes and the cleanup deadline before a new deployment. Use [EKS pricing](https://aws.amazon.com/eks/pricing/), [public IPv4 pricing](https://aws.amazon.com/vpc/pricing/) and a fresh [Sydney estimate](https://calculator.aws/) before creating anything.

| Component in USD | 48 h | 72 h |
| --- | ---: | ---: |
| Standard control plane at $0.10/h | 4.80 | 7.20 |
| One public IPv4 at $0.005/h | 0.24 | 0.36 |
| Worker allowance at an assumed $0.06/h | 2.88 | 4.32 |
| 36 GiB gp3 at an assumed $0.12/GiB-month over 730 h | 0.28 | 0.43 |
| Illustrative subtotal | 8.20 | 12.31 |

Worker and disk allowances are planning inputs, not Sydney quotes. The 36 GiB includes 30 GiB root and 6 GiB requested persistent storage. Excludes T3 surplus CPU credits, image storage, logs, snapshots, transfers, replacement overlap, external API usage and taxes. Budget alerts can lag and do not cap spending. Plan a 48-hour review and a cleanup deadline before hour 72. Do not proceed if projected charges exceed the approved target. Scaling to zero leaves control-plane and storage charges running.

## Workload preparation

**Historical baseline only.** The following `v1.0` images were verified in Sydney and later deleted with their repositories. The digests may no longer be available. The Job and Deployments pull by digest. Reported registry sizes do not predict unpacked disk usage.

| Repository | Digest | Bytes |
| --- | --- | ---: |
| pulseai-backend | `sha256:6453c1db6374ed85b7f0f7f7713cc5611d2b6cb6ee082c4342ba720696723738` | 575826594 |
| pulseai-frontend | `sha256:9ebb6dcc0d47e2ed712b152dee2d5e2bd876fea9de6fae72ed4488bd75d93416` | 26091340 |

Only after refreshing the digest pins, run from the reviewed repository copy in PowerShell 7.3 or newer. This offline step only substitutes the approved 12-digit **registry owner** for `<AWS_ACCOUNT_ID>` in the three image references. Keep the output in the generated temporary directory outside Git. Do not supply credentials. Never apply either directory recursively. Files 00, 01, 02 and 04 from `k8s/local` are shared definitions. Use the EKS versions of storage, credentials and workloads exclusively.

```powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$eks = 'k8s/eks'
$shared = 'k8s/local'
$rendered = & "$eks/render.ps1" -AccountId (Read-Host 'Approved ECR account ID')
Get-ChildItem -LiteralPath $rendered -Name
```

## Fresh deployment after separate provisioning approval

For a fresh deployment, wait until the approved cluster exists. Keep this PowerShell session for the steps below. Review each stage before continuing. Use a trusted AWS profile and kubeconfig. Confirm the intended account independently. Never select the kind context or an alias. A dry-run cannot establish effective permissions or add-on health.

### 1. Verify the cluster and storage driver

The verifier compares the explicit default EKS ARN context and its server URL with the active Sydney cluster returned by AWS. It requires version 1.37. The helper below passes that context on every kubectl operation without changing the current context.

```powershell
$ctx = Read-Host 'Full approved pulseai-eks context ARN'
& "$eks/verify-context.ps1" -Context $ctx
function Invoke-PulseEks {
    & kubectl --context $ctx @args
    if ($LASTEXITCODE -ne 0) { throw 'kubectl failed. Stop this stage.' }
}
foreach ($addon in 'vpc-cni','coredns','kube-proxy','eks-pod-identity-agent','aws-ebs-csi-driver') {
    $status = aws eks describe-addon --region ap-southeast-2 --cluster-name pulseai-eks --addon-name $addon --query addon.status --output text --no-cli-pager
    if ($status -ne 'ACTIVE') { throw "Check $addon before continuing" }
}
Invoke-PulseEks get nodes -L topology.kubernetes.io/zone,kubernetes.io/arch,node.kubernetes.io/instance-type
Invoke-PulseEks get csidriver ebs.csi.aws.com
Invoke-PulseEks -n kube-system get pods -o wide
Invoke-PulseEks -n kube-system rollout status deployment/ebs-csi-controller --timeout=5m
Invoke-PulseEks -n kube-system rollout status daemonset/ebs-csi-node --timeout=5m
Invoke-PulseEks get storageclass
```

Require one Ready amd64 t3.medium in the intended AZ. Verify the Pod Identity Agent, CNI, DNS, proxy and CSI Pods are healthy. Check the two service account associations, worker ECR pull permissions and available CPU, memory, attachment and Pod capacity. Stop if an existing namespace or cluster-wide class belongs to someone else.

### 2. Create the namespace and StorageClass

```powershell
Invoke-PulseEks apply -f "$shared/00-namespace.yaml"
Invoke-PulseEks apply -f "$eks/00-storageclass.yaml"
Invoke-PulseEks get storageclass pulseai-gp3
```

### 3. Apply shared configuration and EKS claims

```powershell
Invoke-PulseEks -n pulseai apply -f "$shared/01-configmap.yaml"
Invoke-PulseEks -n pulseai apply -f "$shared/02-nginx-configmap.yaml"
Invoke-PulseEks -n pulseai apply -f "$shared/04-services.yaml"
Invoke-PulseEks -n pulseai apply -f "$eks/03-persistent-volume-claims.yaml"
Invoke-PulseEks -n pulseai get services,pvc
```

Confirm both Services are ClusterIP. The shared configuration uses Beacon, MCP and disabled LangSmith. Verify repository access before bootstrap. If Beacon is unavailable, use an authorized repository in a separate deployment copy of the ConfigMap so the Job and backend share the same scope. Verify Gemini model availability. Four independent encrypted gp3 ReadWriteOnce volumes total 6 GiB. Claims may remain Pending until scheduling. Bootstrap binds ChromaDB and models (2 GiB each). Backend first mounts memory and traces (1 GiB each). These are fresh volumes. They contain no kind history. Replacement workers need the same AZ as bound volumes.

### 4. Create the runtime Secret once

```powershell
& "$eks/create-secret.ps1" -Context $ctx
```

The helper repeats EKS verification and checks the namespace is Active before masked prompts for the required Gemini key and optional read-only GitHub token. It sends the Secret through stdin with create-only semantics. Use a private terminal without session recording. Do not dump Secrets or store plaintext values in YAML, shell history or logs. Existing Secrets are never replaced. The Job receives only the optional GitHub token. No ECR password, AWS keys or LangSmith keys belong in this Secret.

### 5. Bootstrap the index

First deployment only. Stop if any other Pod uses the ChromaDB claim. Never run a sync concurrently with the backend, even on the same node.

```powershell
Invoke-PulseEks -n pulseai get pods,jobs,deployments
Invoke-PulseEks -n pulseai describe pvc pulseai-chroma-pvc
```

After confirming no existing writer or bootstrap Job, run the bounded Job and inspect its output.

```powershell
Invoke-PulseEks -n pulseai create -f "$rendered/05-bootstrap-job.yaml"
Invoke-PulseEks -n pulseai wait --for=condition=complete job/pulseai-bootstrap --timeout=21m
Invoke-PulseEks -n pulseai logs job/pulseai-bootstrap
Invoke-PulseEks -n pulseai get pvc
```

Require a 384-dimensional embedding, complete GitHub scans and positive verified source and chunk counts before continuing. The current repository can differ from the kind snapshot.

### 6. Start the backend

```powershell
Invoke-PulseEks -n pulseai apply -f "$rendered/06-backend-deployment.yaml"
Invoke-PulseEks -n pulseai rollout status deployment/backend --timeout=6m
Invoke-PulseEks -n pulseai get pods,pvc
```

Require one Ready backend and all four claims Bound. Keep one replica with Recreate for exclusive embedded ChromaDB access.

### 7. Start the frontend

```powershell
Invoke-PulseEks -n pulseai apply -f "$rendered/07-frontend-deployment.yaml"
Invoke-PulseEks -n pulseai rollout status deployment/frontend --timeout=5m
Invoke-PulseEks -n pulseai get pods,services,endpointslices
```

### 8. Access privately

```powershell
Invoke-PulseEks -n pulseai port-forward --address 127.0.0.1 service/frontend 8080:80
```

Keep the terminal open. In another terminal use `Invoke-RestMethod http://127.0.0.1:8080/api/health` and open [the workspace](http://127.0.0.1:8080). Nginx strips `/api` and forwards requests to `backend:8000`. Both sets of probes keep the trusted localhost Host header. Health checks do not exercise Gemini or GitHub. Verify a cited B-21 lookup, a follow-up and semantic search separately. Stop forwarding with Ctrl+C.

## Troubleshooting

- **Wrong context or denied access.** Stop. Check account, ARN context, approved operator CIDR, EKS access entry and namespace RBAC. Never relax TLS checks or bypass organizational restrictions.
- **ImagePullBackOff.** Compare registry owner, region and pinned digest with the approved ECR release. Verify amd64 support, node role pull access, repository policy and outbound ECR/S3 access.
- **Pending PVC with a scheduled consumer.** Inspect claim events and CSI logs. Verify standard EBS CSI, Pod Identity permissions, encryption grants, worker AZ and attachment limits. For permission errors inspect UID, GID and fsGroup 10001 and existing file ownership. Do not run the backend as root.
- **Failed Job.** Check Pod events, Job logs, outbound model/GitHub access and CPU or memory pressure. The Job deadline is 20 minutes. Save diagnostics privately. Only retry after resolving the failure and confirming the backend is stopped, all writers have terminated and the failed Job has been removed. Preserve the claims.
- **Unready frontend.** Inspect backend logs and endpoints first. Frontend readiness checks `/api/health` through the proxy. Check for OOMKilled or scheduling failures on the single worker. Restart the forward if the selected frontend Pod changes.

```powershell
Invoke-PulseEks -n pulseai get events --sort-by=.metadata.creationTimestamp
Invoke-PulseEks -n pulseai describe job pulseai-bootstrap
Invoke-PulseEks -n pulseai logs deployment/backend --tail=60
Invoke-PulseEks -n pulseai logs deployment/frontend --tail=60
```

## Cleanup after the demo

**Destructive.** Obtain separate deletion approval. Reverify the context. Confirm exclusive ownership of the namespace and class. Back up any required data first. The Delete policy can permanently remove underlying EBS volumes.

1. Stop forwarding and new requests. Record the four PVC names, bound PVs and their `spec.csi.volumeHandle` identifiers privately. Stop the frontend and backend, then remove the bootstrap Job and any other consumers. Wait for every application Pod to terminate. Leave the worker, networking, Pod Identity Agent, CSI controller, CSI node plugin and IAM roles operational.
2. Remove only the four approved claims using the EKS claim file. Wait for PV deletion, attachment removal and confirmation that the corresponding EBS volume IDs no longer exist in Sydney. Do not rely solely on PVC disappearance. If cleanup stalls, inspect CSI events and IAM errors. Never strip finalizers to force completion.
3. After storage cleanup, remove the dedicated namespace and unused StorageClass. Verify no other consumers first. Remove the temporary rendered files from the private directory.
4. Only then use the approved eksctl teardown for the node group, add-ons, associations, control plane and dedicated networking. Wait for CloudFormation deletion. Check remaining volumes, snapshots, addresses, ENIs, logs, IAM roles and billing. Retain published ECR images unless separately approved for deletion. Leave kind and shared resources untouched.

Read-only inventory for the first two steps of a future teardown, using that deployment's verified session:

```powershell
& "$eks/verify-context.ps1" -Context $ctx
Invoke-PulseEks -n pulseai get pods,jobs,deployments,pvc
Invoke-PulseEks get pv -o 'custom-columns=PV:.metadata.name,NS:.spec.claimRef.namespace,CLAIM:.spec.claimRef.name,VOLUME:.spec.csi.volumeHandle,STATE:.status.phase'
Invoke-PulseEks get volumeattachments
```
