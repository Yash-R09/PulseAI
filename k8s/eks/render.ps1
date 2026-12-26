#Requires -Version 7.0
# Offline only. Return the path of a fresh temporary directory.
param([Parameter(Mandatory)][ValidatePattern('\A[0-9]{12}\z')][string]$AccountId)

$ErrorActionPreference = 'Stop'
$templates = @('05-bootstrap-job', '06-backend-deployment', '07-frontend-deployment')
$files = @{}
foreach ($name in $templates) {
    $yaml = Get-Content -LiteralPath "$PSScriptRoot/$name.yaml.template" -Raw
    $repo = if ($name -eq '07-frontend-deployment') { 'frontend' } else { 'backend' }
    $pattern = '(?m)^ +image: "<AWS_ACCOUNT_ID>\.dkr\.ecr\.ap-southeast-2\.amazonaws\.com/pulseai-' + $repo + '@sha256:[a-f0-9]{64}"\r?$'
    if ($yaml -cnotmatch $pattern -or ([regex]::Matches($yaml, '<AWS_ACCOUNT_ID>')).Count -ne 1) {
        throw "Unexpected image template in $name"
    }
    $files[$name] = $yaml.Replace('<AWS_ACCOUNT_ID>', $AccountId)
}
$target = Join-Path ([IO.Path]::GetTempPath()) "pulseai-$([guid]::NewGuid())"
$repoRoot = (Resolve-Path "$PSScriptRoot/../..").Path + [IO.Path]::DirectorySeparatorChar
if ([IO.Path]::GetFullPath($target).StartsWith($repoRoot, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Choose a system temporary directory outside the repository.'
}
$null = New-Item -ItemType Directory -Path $target
foreach ($name in $templates) {
    Set-Content -LiteralPath "$target/$name.yaml" -Value $files[$name] -NoNewline -Encoding utf8
}
$target
