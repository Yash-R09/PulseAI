#Requires -Version 7.0
# Live, read-only verification. Require the default EKS ARN context, never an alias.
param([Parameter(Mandatory)][ValidateNotNullOrEmpty()][string]$Context)

$ErrorActionPreference = 'Stop'
if ($Context -cnotmatch '\Aarn:aws:eks:ap-southeast-2:[0-9]{12}:cluster/pulseai-eks\z') {
    throw 'Select the full Sydney pulseai-eks cluster ARN context.'
}
$kubectl = (Get-Command kubectl -CommandType Application -ErrorAction Stop).Source
$aws = (Get-Command aws -CommandType Application -ErrorAction Stop).Source
$view = & $kubectl --context $Context config view --minify -o 'jsonpath={.clusters}'
if ($LASTEXITCODE -ne 0) { throw 'Cannot read the requested context.' }
$entry = @(($view -join [Environment]::NewLine) | ConvertFrom-Json)
if ($entry.Count -ne 1 -or $entry[0].name -cne $Context -or $entry[0].cluster.'insecure-skip-tls-verify' -or
    $entry[0].cluster.'proxy-url' -or $entry[0].cluster.'tls-server-name') {
    throw 'Unexpected cluster mapping or TLS settings.'
}
$info = & $aws eks describe-cluster --name pulseai-eks --region ap-southeast-2 --query 'cluster.[arn,endpoint,status,version]' --output json --no-cli-pager
if ($LASTEXITCODE -ne 0) { throw 'Could not verify EKS identity with the selected AWS profile.' }
$live = ($info -join [Environment]::NewLine) | ConvertFrom-Json
if ($live[0] -cne $Context -or $live[1] -cnotlike 'https://*' -or $live[1] -cne $entry[0].cluster.server -or
    $live[2] -cne 'ACTIVE' -or $live[3] -cne '1.37') {
    throw 'EKS ARN, endpoint, status or version mismatch.'
}
