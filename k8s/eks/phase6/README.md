# Phase 6 | Manual ECR publication and local EKS release

**Prepared for review. No live release has run.** Existing [CI](../../../.github/workflows/ci.yml) remains independent. The [dispatcher](../../../.github/workflows/publish-ecr.yml) calls the [reusable publisher](../../../.github/workflows/ecr-publisher.yml) at the same commit. Neither publishes automatically or connects to Kubernetes. Do not run the live steps until explicitly approved.

## 1. Review and inspect identity first

1. Review the feature branch, action pins, build contexts and [release script](../../../.github/release/publish.py). After approval, land via the protected main review process. Manual dispatch requires the workflow on the default branch. Keep main protected and restrict changes to workflows and publisher code. No PR, fork or push trigger can publish. Both workflows check the repository and owner IDs, protected main ref, caller path, dispatch event and original and rerun actors. Only Yash-R09 is allowed.
2. In Actions select **PulseAI ECR release**, Run workflow, branch **main**, mode **inspect-identity** (default). Leave receipts blank. Both modes use the same publisher job, GitHub-hosted runner type, audience and no GitHub environment. The build is skipped. Inspection requests a GitHub token in memory and prints only six selected fields. No AWS provider or role is needed. It does not invoke AWS, upload artifacts or persist the token. GitHub still provides ordinary workflow and checkout logs. Never enable debug logging or dump contexts.
3. Check the following against the issued claims. Stop on any mismatch. Local decoding is diagnostic only. AWS STS independently validates the token during publication.

| Claim | Required value |
| --- | --- |
| `aud` | `sts.amazonaws.com` |
| `sub` | `repo:Yash-R09@156213609/PulseAI@1506927182:ref:refs/heads/main` |
| `repository_id` | `1506927182` |
| `repository_owner_id` | `156213609` |
| `ref` | `refs/heads/main` |
| `job_workflow_ref` | Observe the entire string from this run. Confirm it names this repository's `.github/workflows/ecr-publisher.yml` at the trusted revision. No suffix is assumed. |

The operator confirmed immutable default subjects. Never add a legacy alternative or wildcard. An environment change, transfer, rename or new workflow ref requires fresh review. If the observed ref is commit-specific, repeat inspection and exact trust approval for each new revision. See [GitHub OIDC](https://docs.github.com/en/actions/reference/security/oidc) and [AWS GitHub condition keys](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_iam-condition-keys.html).

## 2. Separate administrator approval

- The GitHub provider was absent at preflight. An authorized administrator must separately approve and configure the provider for `https://token.actions.githubusercontent.com` with audience `sts.amazonaws.com`. Use a private copy of the [trust](publisher-trust.json.example) and [permissions](publisher-permissions.json.example) templates. Replace `<AWS_ACCOUNT_ID>` in both and `<OBSERVED_JOB_WORKFLOW_REF>` in trust with the exact inspected string. Do not commit rendered copies.
- Review effective SCPs, IAM and repository policies. The dedicated `pulseai-ecr-publisher` role has only the two Sydney repositories and regional registry login. Only `ecr:GetAuthorizationToken` requires resource `*`. There is no EKS, repository creation, deletion or settings permission. Tag naming is enforced by code. Maintain strict IMMUTABLE mode on both repositories.
- After approval set repository Actions variables `PULSE_JOB_WORKFLOW_REF` to the same observed value and `PULSE_ECR_ROLE_ARN` to `arn:aws:iam::<AWS_ACCOUNT_ID>:role/pulseai-ecr-publisher`. These are identifiers. Do not add AWS keys. Only the publisher job receives token minting capability. Its credentials action requests a 30-minute role session. No self-hosted runner or endpoint allowlist change is needed.
- **Private image distribution.** The public repository publishes no image archives, layers, build caches or Docker build records to GitHub. Both images stay in the ephemeral runner's Docker engine until pushed to private ECR. Keep the registry policies private. Only the six inspection claims, verified digest receipts and non-sensitive release metadata belong in public output. Never attach build logs or Docker state to a run.

## 3. Publish an approved commit

Wait for a successful main **push** run of `ci.yml` at the current main SHA. Dispatch **publish** explicitly on main with blank receipts for a fresh SHA. Publication fails closed on missing, ambiguous or unsuccessful CI. Main tip and CI are rechecked before federation and writes. These checks cannot lock the branch during a registry push.

One reusable publisher job checks the identity and CI, builds both linux/amd64 images with Buildx, then checks their local tags, platform, revision, role and CI again before assuming the AWS role. It uses the backend Dockerfile with the repository root and the frontend Dockerfile with the frontend context, retaining `/api`. Build output is suppressed. Reproduce failures locally. No image is run. A single concurrency group serializes publication.

**Trust boundary.** GitHub grants `id-token: write` at job scope. Every step in the publisher job can potentially request an OIDC token, including steps before AWS role assumption. The build command passes only PATH and HOME to Docker, which reduces accidental disclosure but cannot isolate malicious runner code. Combining build and publication relies on trusted protected-main code, reviewed Dockerfiles, build inputs and actions pinned to reviewed full commit SHAs. Never accept untrusted checkouts, caller-supplied build commands or PR artifacts. Review changes to those inputs before dispatch.

Both repositories are preflighted before pushing `sha-<full lowercase commit SHA>`. Only an explicit image-not-found result permits a new push. Each push digest must match ECR, followed by a final pair lookup. Use the successful run summary for the SHA and both manifest digests. The verified `v1.0` baseline stays unchanged.

**Retries.** Treat the two pushes as separate writes. An existing tag without its verified receipt blocks publication. For partial success, inspect the earlier trusted run's verified receipt line and independently reconcile the same SHA, repository and ECR digest. Start a fresh dispatch with that digest in `backend_receipt` or `frontend_receipt` and leave the missing image's field blank. For a fully published pair supply both trusted receipts to reverify without writing. Receipt inputs are operator assertions, not signed attestations. Never copy an unknown tag's digest to bypass a conflict. If a push succeeded without a trusted receipt, stop for manual investigation. Do not delete or overwrite tags. Rebuilds can differ.

## 4. Operator-controlled rollout

Use PowerShell 7.3+ from the repository root on the approved operator network. This requires a trusted profile and kubeconfig, EKS DescribeCluster, ECR DescribeImages, namespace read and Deployment patch access. The [helper](release.ps1) requires the full default ARN context in the same account as ECR and calls the existing [verifier](../verify-context.ps1). Keep private endpoint access and the approved operator /32. Do not add runner addresses.

Require a successful release pair, a maintenance window, no competing writers and compatible schemas. Review backups and prior digest availability. This procedure changes only Deployment container images. Never rerun bootstrap or recreate Secrets, claims, ConfigMaps or the namespace. Stop for separate review if a release needs migration or reindexing.

```powershell
$helper = './k8s/eks/phase6/release.ps1'
$ctx = Read-Host 'Approved full EKS ARN context'
$release = @{
    Context = $ctx
    Commit = Read-Host 'Approved full main commit'
    BackendDigest = Read-Host 'Verified backend sha256 digest'
    FrontendDigest = Read-Host 'Verified frontend sha256 digest'
}
& $helper @release -Preview
```

Preview is **live server dry-run**. Review the target pair and confirm the current deployment is healthy. Then, with explicit approval:

```powershell
& $helper @release
```

The helper checks completed bootstrap, four Bound claims, deployment layout, old ECR digests and new tag-to-digest mappings. It saves previous and target image references and context under `$HOME/.pulseai-releases` before writes. Protect that directory. The record includes account-specific metadata and must stay outside Git. Each stage requires typed confirmation. A JSON Patch tests container name and old image before replacing only the image. The single backend briefly interrupts service. Check health and proxy readiness before approving the frontend. A timeout or refusal stops further changes without automatic rollback.

Use [private port-forwarding](../README.md#8-access-privately) in another terminal. Restart the forward after frontend replacement if needed. Verify both digests, readiness, PVC bindings, the completed Job, a live citation, semantic retrieval and previous session history. Keep the prior pair until recovery is no longer needed.

## 5. Restore or clean up

Use only the trusted record printed for this release. Restore validates the cluster, current template against the recorded pair and prior digests against ECR. Already restored components are skipped. The backend goes first because frontend readiness depends on it. If an unrelated rollout has changed either template, stop. A matching template alone does not establish health.

```powershell
$record = Read-Host 'Private recovery JSON path'
& $helper -Context $ctx -Restore $record -Preview
# After separate approval
& $helper -Context $ctx -Restore $record
```

Repeat functional checks. Restoring images cannot undo data changes. Close the local forward, protect recovery records and allow GitHub to discard the ephemeral runner. Preserve images in use. IAM removal and ECR retention require independent administrator approval. For full teardown, follow the [EBS-first cleanup order](../README.md#cleanup-after-the-demo).

## Offline checks

```powershell
python -B -m unittest discover -s .github/release -v
& ./k8s/eks/phase6/test-release.ps1
```

These checks use synthetic claims, registry responses and mocked rollout previews. They cannot verify issued claims, IAM acceptance, hosted builds, image push or live Kubernetes behavior.
