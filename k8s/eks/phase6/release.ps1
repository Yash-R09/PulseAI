#Requires -Version 7.3
[CmdletBinding(DefaultParameterSetName='Release')]
param(
    [Parameter(Mandatory)][string]$Context,
    [Parameter(Mandatory,ParameterSetName='Release')][ValidateScript({$_ -cmatch '\A[a-f0-9]{40}\z'})][string]$Commit,
    [Parameter(Mandatory,ParameterSetName='Release')][string]$BackendDigest,
    [Parameter(Mandatory,ParameterSetName='Release')][string]$FrontendDigest,
    [Parameter(Mandatory,ParameterSetName='Restore')][string]$Restore,
    [switch]$Preview
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$restoring = $PSCmdlet.ParameterSetName -eq 'Restore'
$apps = @('backend','frontend')
$claims = 'pulseai-chroma-pvc','pulseai-memory-pvc','pulseai-models-pvc','pulseai-traces-pvc'

function Confirm-PulseContext {
    & "$PSScriptRoot/../verify-context.ps1" -Context $Context
}

function Invoke-PulseKube {
    & kubectl --context $Context -n pulseai @args
    if ($LASTEXITCODE -ne 0) { throw 'Kubernetes command failed.' }
}

function Get-PulseDigest([string]$App, [string]$Image) {
    $prefix = "$registry/pulseai-$App@"
    if (!$Image.StartsWith($prefix, [StringComparison]::Ordinal) -or
        $Image.Substring($prefix.Length) -cnotmatch '\Asha256:[0-9a-f]{64}\z') {
        throw "Unexpected $App image. Require the approved repository and a pinned digest."
    }
    return $Image.Substring($prefix.Length)
}

function Confirm-PulseImage([string]$App, [string]$Image, [string]$Tag) {
    $digest = Get-PulseDigest $App $Image
    $lookup = if ($Tag) { "imageTag=$Tag" } else { "imageDigest=$digest" }
    $found = & aws ecr describe-images --region ap-southeast-2 --registry-id $account --repository-name "pulseai-$App" --image-ids $lookup --query 'imageDetails[0].imageDigest' --output text --no-cli-pager
    if ($LASTEXITCODE -ne 0 -or $found -cne $digest) { throw "Cannot verify $App digest in ECR." }
}

function Get-PulseImage([string]$App) {
    $deployment = Invoke-PulseKube get "deployment/$App" -o json | ConvertFrom-Json
    $containers = $deployment.spec.template.spec.containers
    if ($containers.Count -ne 1 -or $containers[0].name -cne $App -or $deployment.spec.replicas -ne 1 -or
        ($App -eq 'backend' -and $deployment.spec.strategy.type -cne 'Recreate')) {
        throw "Unexpected deployment layout for $App."
    }
    return $containers[0].image
}

function Confirm-PulseStorage {
    $job = Invoke-PulseKube get job/pulseai-bootstrap -o json | ConvertFrom-Json
    if ($job.status.active -or !($job.status.conditions | Where-Object { $_.type -eq 'Complete' -and $_.status -eq 'True' })) {
        throw 'Bootstrap must be complete and inactive.'
    }
    $pvcs = (Invoke-PulseKube get pvc -o json | ConvertFrom-Json).items
    foreach ($name in $claims) {
        $bound = @($pvcs | Where-Object { $_.metadata.name -ceq $name -and $_.status.phase -eq 'Bound' -and !$_.metadata.deletionTimestamp })
        if ($bound.Count -ne 1) { throw "Missing or unavailable claim $name." }
    }
}

function New-PulsePatch([string]$App, [string]$From, [string]$To) {
    $base = '/spec/template/spec/containers/0'
    ConvertTo-Json -Compress -InputObject @(
        @{op='test'; path="$base/name"; value=$App}
        @{op='test'; path="$base/image"; value=$From}
        @{op='replace'; path="$base/image"; value=$To}
    )
}

function Invoke-PulseRelease {
    Confirm-PulseContext
    $account = $Context.Split(':')[4]
    $registry = "$account.dkr.ecr.ap-southeast-2.amazonaws.com"
    Confirm-PulseStorage
    $current = @{}
    $next = @{}
    if ($restoring) {
        $record = Get-Content -LiteralPath $Restore -Raw | ConvertFrom-Json -AsHashtable
        if ($record.context -cne $Context -or $record.commit -cnotmatch '\A[a-f0-9]{40}\z') {
            throw 'Invalid recovery record or wrong cluster.'
        }
    }
    foreach ($app in $apps) {
        $current[$app] = Get-PulseImage $app
        $null = Get-PulseDigest $app $current[$app]
        if ($restoring) {
            $next[$app] = $record.previous[$app]
            if ($current[$app] -cnotin @($record.target[$app], $next[$app])) {
                throw "Unexpected $app drift. Reconcile before rollback."
            }
            Confirm-PulseImage $app $next[$app] ''
        } else {
            $digest = if ($app -eq 'backend') { $BackendDigest } else { $FrontendDigest }
            $next[$app] = "$registry/pulseai-$app@$digest"
            Confirm-PulseImage $app $current[$app] ''
            Confirm-PulseImage $app $next[$app] "sha-$Commit"
            Invoke-PulseKube rollout status "deployment/$app" --timeout=30s
        }
    }
    # Restore the backend first so frontend readiness can use /api/health again.
    $pending = @($apps | Where-Object { $current[$_] -cne $next[$_] })
    if (!$pending.Count) { Write-Host 'Both image references already match.'; return }
    $patches = @{}
    foreach ($app in $pending) {
        $patches[$app] = New-PulsePatch $app $current[$app] $next[$app]
        Write-Host "$app -> $(Get-PulseDigest $app $next[$app])"
        Invoke-PulseKube patch "deployment/$app" --type=json --patch $patches[$app] --dry-run=server -o name
    }
    if ($Preview) { Write-Host 'Server preview complete. No changes applied.'; return }
    if (!$restoring) {
        $dir = Join-Path $HOME '.pulseai-releases'
        $root = (Resolve-Path "$PSScriptRoot/../../..").Path + [IO.Path]::DirectorySeparatorChar
        if ([IO.Path]::GetFullPath($dir).StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Recovery directory must be outside the checkout.'
        }
        $null = New-Item -Type Directory -Path $dir -Force
        $file = Join-Path $dir "$Commit-$([guid]::NewGuid()).json"
        @{context=$Context; commit=$Commit; previous=$current; target=$next} |
            ConvertTo-Json -Depth 4 | Out-File -LiteralPath $file -NoClobber -Encoding utf8
        Write-Host "Keep this private recovery record: $file"
    }
    foreach ($app in $pending) {
        $verb = if ($restoring) { 'RESTORE' } else { 'RELEASE' }
        if ((Read-Host "Type $verb $app to proceed") -cne "$verb $app") { throw 'Stopped by operator.' }
        Confirm-PulseContext
        Confirm-PulseStorage
        foreach ($component in $apps) {
            if ((Get-PulseImage $component) -cne $current[$component]) { throw 'Deployment drift. Stop.' }
        }
        Invoke-PulseKube patch "deployment/$app" --type=json --patch $patches[$app] -o name
        Invoke-PulseKube rollout status "deployment/$app" --timeout=6m
        if ((Get-PulseImage $app) -cne $next[$app]) { throw 'Rolled out unexpected image.' }
        $current[$app] = $next[$app]
    }
    Confirm-PulseStorage
    foreach ($app in $apps) { Invoke-PulseKube rollout status "deployment/$app" --timeout=6m }
}

Invoke-PulseRelease
