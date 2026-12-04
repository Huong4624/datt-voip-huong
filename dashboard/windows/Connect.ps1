param(
 [Parameter(Mandatory=$true)][string]$Vm,
 [Parameter(Mandatory=$true)][string]$LabRoot,
 [Parameter(Mandatory=$true)][string]$Python,
 [switch]$Once
)
$ErrorActionPreference = 'Stop'
$AppRoot = Split-Path $PSScriptRoot -Parent
if ($Vm -notmatch '^[A-Za-z0-9_.-]+@[A-Za-z0-9.-]+$') { throw 'Use user@IP' }
if (-not (Test-Path -LiteralPath $Python)) { throw 'Supply -Python with the full path of your working python.exe.' }
if (-not (Test-Path -LiteralPath (Join-Path $LabRoot 'collector\results'))) { throw 'LabRoot is not the Day28 folder.' }
$PrivateDir = Join-Path $AppRoot '.private'
New-Item -ItemType Directory -Force -Path $PrivateDir | Out-Null
$TokenFile = Join-Path $PrivateDir 'ingest.token'
if (-not (Test-Path -LiteralPath $TokenFile)) {
 & scp "${Vm}:VoIPDesk/var/ingest.token" $TokenFile
 if ($LASTEXITCODE -ne 0) { throw 'Install VoIPDesk at ~/VoIPDesk on the VM first.' }
}
$Params = @((Join-Path $AppRoot 'publisher.py'), '--root', $LabRoot, '--token-file', $TokenFile)
if ($Once) { $Params += '--once' }
& $Python @Params
if ($LASTEXITCODE -ne 0) { throw 'Publisher failed. Check tunnel and error above.' }
