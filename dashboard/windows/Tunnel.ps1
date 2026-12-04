param([Parameter(Mandatory=$true)][string]$Vm)
$ErrorActionPreference = 'Stop'
if ($Vm -notmatch '^[A-Za-z0-9_.-]+@[A-Za-z0-9.-]+$') { throw 'Use user@IP, for example user@lab-host' }
Write-Host 'Dashboard: http://127.0.0.1:8503 . Keep this window open.'
& ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -o ServerAliveCountMax=3 -L 127.0.0.1:8503:127.0.0.1:8501 -L 127.0.0.1:8877:127.0.0.1:8877 $Vm
if ($LASTEXITCODE -ne 0) { throw 'Tunnel stopped. Check VM address/account and port conflicts.' }
