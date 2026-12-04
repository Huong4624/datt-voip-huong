param([switch]$Setup,[string]$Python = '',[int]$Port = 8504)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$VenvPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $VenvPython)) {
    if (-not $Setup) { throw 'Run .\Start-Web.ps1 -Setup once to create the dashboard environment.' }
    if (-not $Python) {
        if (Get-Command py -ErrorAction SilentlyContinue) {
            foreach ($Tag in @('-3.13','-3.12','-3.11')) {
                try { $Candidate = & py $Tag -c 'import sys; print(sys.executable)' 2>$null }
                catch { continue }
                if ($LASTEXITCODE -eq 0 -and $Candidate) { $Python = [string]($Candidate | Select-Object -Last 1); break }
            }
        }
    }
    if (-not $Python -or -not (Test-Path -LiteralPath $Python)) { throw 'Python 3.11-3.13 is required for these pinned dashboard packages. Run py -0p, then supply -Python with the full python.exe path. The collector environment is unchanged.' }
    & $Python -c 'import sys; assert (3,11) <= sys.version_info[:2] <= (3,13), "Use Python 3.11-3.13 for this dashboard"'
    if ($LASTEXITCODE -ne 0) { throw 'Unsupported dashboard interpreter. See README.md.' }
    & $Python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create dashboard virtual environment.' }
}
if ($Setup) {
    & $VenvPython -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Package installation failed. Preserve the error text and retry setup after resolving it.' }
}
& $VenvPython -m streamlit run app.py --server.address=127.0.0.1 --server.port=$Port --server.headless=true --browser.gatherUsageStats=false
if ($LASTEXITCODE -ne 0) { throw 'Dashboard stopped with an error.' }
