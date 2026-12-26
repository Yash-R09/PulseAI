#Requires -Version 7.0
# Run from an interactive PowerShell session. Never dot-source this script.
param([Parameter(Mandatory)][ValidateNotNullOrEmpty()][string]$Context)

$ErrorActionPreference = 'Stop'
& "$PSScriptRoot/verify-context.ps1" -Context $Context
$kubectl = (Get-Command kubectl -CommandType Application -ErrorAction Stop).Source
$phase = & $kubectl --context $Context --request-timeout=15s get namespace pulseai -o 'jsonpath={.status.phase}'
if ($LASTEXITCODE -ne 0 -or $phase -ne 'Active') {
    throw 'The pulseai namespace must be Active on the verified EKS cluster.'
}

$gemini = $github = $manifest = $process = $null
$created = $false
try {
    $gemini = Read-Host 'GEMINI_API_KEY (required)' -AsSecureString
    if (-not $gemini.Length) { throw 'A Gemini key is required.' }
    $github = Read-Host 'GITHUB_TOKEN (optional, Enter to skip)' -AsSecureString

    # Only create. A concurrent or previously existing Secret cannot be overwritten.
    $process = [System.Diagnostics.Process]::new()
    $start = $process.StartInfo
    $start.FileName = $kubectl
    foreach ($arg in @('--context', $Context, '--namespace', 'pulseai', '--request-timeout=30s', 'create', '-f', '-')) {
        $start.ArgumentList.Add($arg)
    }
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardInput = $true
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    $start.StandardInputEncoding = [System.Text.UTF8Encoding]::new($false)

    $manifest = @{
        apiVersion = 'v1'
        kind = 'Secret'
        metadata = @{ name = 'pulseai-secrets'; namespace = 'pulseai' }
        type = 'Opaque'
        stringData = @{}
    }
    $manifest.stringData.GEMINI_API_KEY = [System.Net.NetworkCredential]::new('', $gemini).Password.Trim()
    if (-not $manifest.stringData.GEMINI_API_KEY) { throw 'A Gemini key is required.' }
    if ($github.Length) {
        $manifest.stringData.GITHUB_TOKEN = [System.Net.NetworkCredential]::new('', $github).Password.Trim()
        if (-not $manifest.stringData.GITHUB_TOKEN) { throw 'Invalid GitHub token input.' }
    }

    # Suppress both streams, including validation errors that might echo input.
    [void]$process.Start()
    $outDrain = $process.StandardOutput.BaseStream.CopyToAsync([System.IO.Stream]::Null)
    $errDrain = $process.StandardError.BaseStream.CopyToAsync([System.IO.Stream]::Null)
    try {
        $process.StandardInput.WriteLine((ConvertTo-Json -InputObject $manifest -Depth 5 -Compress))
    } finally {
        $process.StandardInput.Close()
    }
    $process.WaitForExit()
    $outDrain.GetAwaiter().GetResult()
    $errDrain.GetAwaiter().GetResult()
    $created = $process.ExitCode -eq 0
} catch {
    throw 'Secret setup interrupted. Check the required Gemini input and local kubectl access.'
} finally {
    if ($null -ne $manifest) { $manifest.stringData.Clear() }
    if ($null -ne $gemini) { $gemini.Dispose() }
    if ($null -ne $github) { $github.Dispose() }
    if ($null -ne $process) { $process.Dispose() }
    $gemini = $github = $manifest = $process = $null
}
if (-not $created) {
    throw 'Creation failed. Check for an existing pulseai-secrets Secret or insufficient permissions. Nothing was replaced.'
}
Write-Output 'Created pulseai-secrets in pulseai-eks/pulseai.'
