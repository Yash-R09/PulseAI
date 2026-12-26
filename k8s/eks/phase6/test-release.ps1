#Requires -Version 7.3
# Use only parsed functions and synthetic data. Never invoke the live entry point.
$ErrorActionPreference = 'Stop'
$tokens = $errors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile("$PSScriptRoot/release.ps1",[ref]$tokens,[ref]$errors)
if ($errors) { throw 'Parse failed' }
foreach ($fn in $ast.EndBlock.Statements) {
    if ($fn -is [Management.Automation.Language.FunctionDefinitionAst] -and
        $fn.Name -notin 'Confirm-PulseContext','Invoke-PulseKube') {
        . ([scriptblock]::Create($fn.Extent.Text))
    }
}
function Confirm-PulseContext { if ($Context -eq 'kind-pulseai') { throw 'Wrong cluster' } }
function aws {
    $script:LASTEXITCODE=0
    if ($args[0] -ne 'ecr' -or $args[1] -ne 'describe-images') { throw 'Unexpected AWS command' }
    $id=$args[$args.IndexOf('--image-ids')+1]
    if ($id.StartsWith('imageDigest=')) { return $id.Split('=')[1] }
    if ($badEcr) { return 'wrong' }
    if ($args -contains 'pulseai-backend') { return $BackendDigest }
    return $FrontendDigest
}
function kubectl { throw 'Native access forbidden' }
function Read-Host { throw 'Unexpected prompt' }
function Invoke-PulseKube {
    if ($args[0] -eq 'rollout') { return }
    if ($args[0] -eq 'patch') {
        if ($args -notcontains '--dry-run=server') { throw 'Mutation forbidden' }
        $patch = $args[$args.IndexOf('--patch')+1] | ConvertFrom-Json
        if (($patch.op -join ',') -ne 'test,test,replace' -or $patch[2].path -ne '/spec/template/spec/containers/0/image') {
            throw 'Unsafe patch'
        }
        $script:order += $args[1]
        return
    }
    if ($args[0] -ne 'get') { throw 'Unexpected command' }
    switch ($args[1]) {
        'job/pulseai-bootstrap' { return '{"status":{"conditions":[{"type":"Complete","status":"True"}]}}' }
        'pvc' {
            $items = foreach ($name in $claims) { @{metadata=@{name=$name};status=@{phase=$phase}} }
            return @{items=$items} | ConvertTo-Json -Depth 6
        }
        default {
            $app = $args[1].Split('/')[1]
            $image = "$registry/pulseai-$app@$old"
            $spec = @{replicas=1;strategy=@{type='Recreate'};template=@{spec=@{containers=@(@{name=$app;image=$image})}}}
            return @{spec=$spec} | ConvertTo-Json -Depth 8
        }
    }
}
function Assert-Rejected([string]$Pattern) {
    try { Invoke-PulseRelease } catch {
        if ($_.Exception.Message -like $Pattern) { return }
        throw
    }
    throw 'Expected a refusal'
}
$apps = 'backend','frontend'
$claims = 'pulseai-chroma-pvc','pulseai-memory-pvc','pulseai-models-pvc','pulseai-traces-pvc'
$old = 'sha256:' + 'a'*64
$BackendDigest = 'sha256:' + 'b'*64
$FrontendDigest = 'sha256:' + 'c'*64
$Commit = 'a'*40
$Preview = $true
$restoring = $false
$phase = 'Pending'
$badEcr = $false
$order = @()
$Context = 'kind-pulseai'
Assert-Rejected 'Wrong cluster'
$Context = 'arn:aws:eks:ap-southeast-2:' + '0'*12 + ':cluster/pulseai-eks'
Assert-Rejected 'Missing or unavailable*'
$phase = 'Bound'
$badEcr = $true
Assert-Rejected 'Cannot verify*'
$badEcr = $false
$FrontendDigest = 'latest'
Assert-Rejected 'Unexpected frontend image*'
$FrontendDigest = 'sha256:' + 'c'*64
Invoke-PulseRelease
if (($order -join ',') -ne 'deployment/backend,deployment/frontend') { throw 'Preview sequence failed' }
$restoring = $true
$Restore = 'synthetic'
function Get-Content {
    $repo = ('0'*12) + '.dkr.ecr.ap-southeast-2.amazonaws.com/pulseai-'
    @{context=$Context;commit=$Commit;target=@{backend="$($repo)backend@$old";frontend="$($repo)frontend@$old"}
      previous=@{backend="$($repo)backend@$BackendDigest";frontend="$($repo)frontend@$FrontendDigest"}} | ConvertTo-Json
}
$order = @()
Invoke-PulseRelease
if ($order.Count -ne 2) { throw 'Restore preview failed' }
Write-Host 'PASS mocked release and restore previews and four refusals.'
