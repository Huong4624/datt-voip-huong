param([Parameter(Mandatory=$true)][string]$ZipPath)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (-not (Test-Path -LiteralPath $ZipPath)) { throw 'Evidence ZIP does not exist.' }
$Python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $Python)) { throw 'Run Start-Web.ps1 -Setup first.' }
& $Python .\research.py --zip $ZipPath
if ($LASTEXITCODE -ne 0) { throw 'Import stopped. Review the message; existing measurements were not replaced.' }
