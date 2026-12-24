# Operator dry-run / isolated fixture launcher. Does not deploy or install.
param(
    [Parameter(Mandatory=$true)][ValidateSet('plan','freeze-fixture','serve-fixture','formal-start')][string]$Action,
    [Parameter(Mandatory=$true)][string]$Config,
    [ValidatePattern('^[0-9a-f]{64}$')][string]$PlanDigest,
    [switch]$ConfirmFixture
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$cfg = (Resolve-Path -LiteralPath $Config).Path
$arguments = @('-B','-X','utf8','-m','amadeus.web_component_operator_host',$Action,'--config',$cfg)
if ($Action -eq 'freeze-fixture') {
    if (-not $ConfirmFixture) { throw 'Explicit fixture freeze confirmation required.' }
    $arguments += '--confirm-fixture'
}
if ($Action -eq 'serve-fixture') {
    if (-not $PlanDigest) { throw 'Exact fixture plan digest required.' }
    $arguments += @('--plan-digest',$PlanDigest)
    Write-Host 'Fixture login password is read on stdin. No actual account or production credential.'
}
& python @arguments
exit $LASTEXITCODE
