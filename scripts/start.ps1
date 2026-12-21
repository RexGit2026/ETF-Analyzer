$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $PSScriptRoot
Set-Location $RootDir

$Python = Join-Path $RootDir ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    Write-Error "找不到 .venv\Scripts\python.exe，請先建立虛擬環境並安裝 requirements.txt。"
    exit 1
}

Write-Host "正在啟動台美股 ETF 持股成分與規模拆解分析系統..." -ForegroundColor Cyan
Write-Host "網址：http://127.0.0.1:8000 （按 Ctrl+C 停止服務）" -ForegroundColor Green

Start-Job -ScriptBlock {
    Start-Sleep -Seconds 2
    Start-Process "http://127.0.0.1:8000"
} | Out-Null

& $Python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
