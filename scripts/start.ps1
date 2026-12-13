# One-command local startup (Windows PowerShell):  powershell -ExecutionPolicy Bypass -File scripts\start.ps1
# Requires: Python 3.11+, Node.js 20+ (22+ recommended), Git.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

if (-not (Test-Path ".env")) {
  Copy-Item ".env.example" ".env"
  Write-Host "Created .env from .env.example. Add GEMINI_API_KEY or ANTHROPIC_API_KEY, then run again."
  exit 1
}
New-Item -ItemType Directory -Force -Path "data\logs" | Out-Null

if (-not (Test-Path ".venv")) { python -m venv .venv }
$Py = Join-Path $Root ".venv\Scripts\python.exe"
& $Py -m pip install -q -r backend\task1-knowledge-brain\requirements.txt -r backend\task3-meeting-to-scope\requirements.txt

Push-Location backend\task2-inbox-agent
if (-not (Test-Path "node_modules")) { npm install --no-fund --no-audit }
npm run build --silent
Pop-Location
Push-Location frontend
if (-not (Test-Path "node_modules")) { npm install --no-fund --no-audit }
Pop-Location

$procs = @()
$procs += Start-Process -PassThru -NoNewWindow -FilePath $Py -ArgumentList "-m","uvicorn","app.main:app","--host","127.0.0.1","--port","8001" -WorkingDirectory "$Root\backend\task1-knowledge-brain" -RedirectStandardOutput "$Root\data\logs\task1.log" -RedirectStandardError "$Root\data\logs\task1.err.log"
Start-Sleep -Seconds 2
$procs += Start-Process -PassThru -NoNewWindow -FilePath "node" -ArgumentList "dist/server.js" -WorkingDirectory "$Root\backend\task2-inbox-agent" -RedirectStandardOutput "$Root\data\logs\task2.log" -RedirectStandardError "$Root\data\logs\task2.err.log"
$procs += Start-Process -PassThru -NoNewWindow -FilePath $Py -ArgumentList "-m","uvicorn","app.main:app","--host","127.0.0.1","--port","8003" -WorkingDirectory "$Root\backend\task3-meeting-to-scope" -RedirectStandardOutput "$Root\data\logs\task3.log" -RedirectStandardError "$Root\data\logs\task3.err.log"
$procs += Start-Process -PassThru -NoNewWindow -FilePath "cmd.exe" -ArgumentList "/c","npx vite --host 127.0.0.1 --port 5173" -WorkingDirectory "$Root\frontend" -RedirectStandardOutput "$Root\data\logs\frontend.log" -RedirectStandardError "$Root\data\logs\frontend.err.log"

Write-Host ""
Write-Host "AI Tech Consultant is starting:"
Write-Host "  Frontend        http://localhost:5173"
Write-Host "  Knowledge Brain http://localhost:8001/docs"
Write-Host "  Inbox Agent     http://localhost:8002/health"
Write-Host "  Meeting->Scope  http://localhost:8003/docs"
Write-Host "Logs: data\logs\   Press Enter to stop all services."
[void][System.Console]::ReadLine()
foreach ($p in $procs) { if (-not $p.HasExited) { Stop-Process -Id $p.Id -Force } }
