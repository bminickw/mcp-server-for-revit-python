# Spatial BIM Fabrication - one-click dev launcher (Windows)
# Starts the API (port 8000) and the web app (port 5173) in two windows and opens the browser.
# Requires: Python 3.11+ (python.org or Microsoft Store) and Node.js 20+.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$backend = Join-Path $root "backend"
$frontend = Join-Path $root "frontend"

function Need($cmd, $hint) {
  if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) { Write-Host "Missing '$cmd'. $hint" -ForegroundColor Red; exit 1 }
}
Need python "Install Python 3.11+ from https://www.python.org/downloads/ (tick 'Add to PATH')."
Need npm    "Install Node.js LTS from https://nodejs.org/."

# ---- backend
Push-Location $backend
if (-not (Test-Path ".venv")) { Write-Host "Creating Python environment..."; python -m venv .venv }
& ".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
& ".venv\Scripts\python.exe" -m pip install --quiet -e "."
if (-not (Test-Path ".env")) {
  Copy-Item ".env.example" ".env"
  $key = -join ((48..57 + 97..122) | Get-Random -Count 48 | ForEach-Object { [char]$_ })
  (Get-Content ".env") -replace "change-me-to-a-long-random-string", $key | Set-Content ".env"
}
Write-Host "Starting API on http://127.0.0.1:8000 ..."
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$backend'; .\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000"
Pop-Location

# ---- frontend
Push-Location $frontend
if (-not (Test-Path "node_modules")) { Write-Host "Installing web app packages..."; npm install --no-audit --no-fund }
Write-Host "Starting web app on http://localhost:5173 ..."
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$frontend'; npm run dev"
Pop-Location

# ---- wait for the API, then open the browser
$ok = $false
for ($i = 0; $i -lt 40 -and -not $ok; $i++) {
  Start-Sleep -Seconds 1
  try { $r = Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:8000/api/health" -TimeoutSec 2; if ($r.StatusCode -eq 200) { $ok = $true } } catch {}
}
Start-Sleep -Seconds 2
Start-Process "http://localhost:5173"
Write-Host ""
Write-Host "Spatial BIM Fabrication is running." -ForegroundColor Green
Write-Host "  Web app : http://localhost:5173"
Write-Host "  API docs: http://127.0.0.1:8000/docs"
Write-Host "  Login   : admin@spatialbim.com / admin   (demo users: brandon@, shop@, qc@, field@, viewer@spatialbim.com; password = name before the @)"
Write-Host "Close the two PowerShell windows to stop."
